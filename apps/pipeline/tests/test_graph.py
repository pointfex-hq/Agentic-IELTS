import json
import random
from collections.abc import Callable, Iterator
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import cli
import pytest
from alembic import command
from alembic.config import Config
from assemble import (
    AssemblyGroup,
    AssemblyQuestion,
    AssemblySection,
    assemble_sections,
    assign_question_numbers,
)
from graphs.generation import (
    NODE_NAMES,
    GenerationState,
    NodeHandler,
    RunLockedError,
    _extract_keys_node,
    _generate_questions_node,
    build_generation_graph,
    create_generation_run,
    resume_generation,
    run_generation,
    run_lock,
)
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from models import Script
from sqlalchemy import Connection, func, select
from sqlalchemy.orm import Session

from listening_core.db.models import Audio, GenerationRun, ListeningTest, Section
from listening_core.db.models import Question as QuestionRecord
from listening_core.db.models import QuestionGroup as QuestionGroupRecord
from listening_core.db.session import database_engine
from listening_core.llm.client import LLMUsage
from listening_core.llm.fake import FakeLLMClient
from listening_core.schemas.question_bank import (
    Evidence,
    Question,
    QuestionGroup,
    QuestionType,
    WordLimit,
)
from listening_core.schemas.transcript import Segment, Transcript

if TYPE_CHECKING:
    import plan_section as plan_module
    from extract_keys_evidence import KeyedGroup
    from save_to_bank import save_to_bank
    from validate_solver import SectionValidation, ValidationMetrics
else:
    import nodes.plan_section as plan_module
    from nodes.extract_keys_evidence import KeyedGroup
    from nodes.save_to_bank import save_to_bank
    from nodes.validate_solver import SectionValidation, ValidationMetrics


def _validation(passed: bool) -> SectionValidation:
    rejected = 0 if passed else 1
    return SectionValidation(
        passed=passed,
        feedback=[] if passed else ["revise question evidence"],
        metrics=ValidationMetrics(
            questions=10,
            rejected=rejected,
            reject_rate=rejected / 10,
            by_reason={},
            reject_rate_by_reason={},
        ),
        prompt_version={},
    )


def _fake_nodes(results: list[bool]) -> tuple[dict[str, NodeHandler], dict[str, int]]:
    calls = {name: 0 for name in NODE_NAMES}
    outcomes = iter(results)

    def passthrough(name: str) -> NodeHandler:
        def node(state: GenerationState) -> GenerationState:
            calls[name] += 1
            return state

        return node

    nodes = {name: passthrough(name) for name in NODE_NAMES}

    def validate(state: GenerationState) -> GenerationState:
        calls["validate_solver"] += 1
        return state.model_copy(update={"validation": _validation(next(outcomes))})

    def save(state: GenerationState) -> GenerationState:
        calls["save_to_bank"] += 1
        return state.model_copy(update={"status": "validated"})

    def needs_human(state: GenerationState) -> GenerationState:
        calls["needs_human"] += 1
        return state.model_copy(update={"status": "needs_human"})

    nodes.update(
        {
            "validate_solver": validate,
            "save_to_bank": save,
            "needs_human": needs_human,
        }
    )
    return nodes, calls


def _initial_state() -> GenerationState:
    return GenerationState(
        section_no=1,
        topic="Community centre membership enquiry",
        accent_profile="british",
    )


def _run(
    results: list[bool],
    *,
    checkpointer: MemorySaver | None = None,
    interrupt_before: list[str] | None = None,
) -> tuple[object, dict[str, int]]:
    nodes, calls = _fake_nodes(results)
    graph = build_generation_graph(
        checkpointer=checkpointer,
        node_overrides=nodes,
        interrupt_before=interrupt_before,
    )
    config: RunnableConfig = {"configurable": {"thread_id": "test-run"}}
    result = graph.invoke(_initial_state().model_dump(mode="json"), config=config)
    return result, calls


def test_generation_graph_happy_path_reaches_validated() -> None:
    result, calls = _run([True])

    state = GenerationState.model_validate(result)
    assert state.status == "validated"
    assert state.retry_count == 0
    assert calls["validate_solver"] == 1
    assert calls["save_to_bank"] == 1
    assert calls["needs_human"] == 0


def test_generation_graph_retries_once_then_succeeds() -> None:
    result, calls = _run([False, True])

    state = GenerationState.model_validate(result)
    assert state.status == "validated"
    assert state.retry_count == 1
    assert calls["validate_solver"] == 2
    assert calls["generate_questions"] == 2
    assert calls["save_to_bank"] == 1


def test_generation_graph_routes_to_needs_human_after_two_retries() -> None:
    result, calls = _run([False, False, False])

    state = GenerationState.model_validate(result)
    assert state.status == "needs_human"
    assert state.retry_count == 2
    assert calls["validate_solver"] == 3
    assert calls["generate_questions"] == 3
    assert calls["needs_human"] == 1
    assert calls["save_to_bank"] == 0


def test_generation_graph_resumes_from_checkpoint() -> None:
    checkpointer = MemorySaver()
    nodes, calls = _fake_nodes([True])
    interrupted = build_generation_graph(
        checkpointer=checkpointer,
        node_overrides=nodes,
        interrupt_before=["write_script"],
    )
    config: RunnableConfig = {"configurable": {"thread_id": "resume-run"}}
    interrupted.invoke(_initial_state().model_dump(mode="json"), config=config)
    assert interrupted.get_state(config).next == ("write_script",)

    resumed = build_generation_graph(checkpointer=checkpointer, node_overrides=nodes)
    result = resumed.invoke(None, config=config)

    state = GenerationState.model_validate(result)
    assert state.status == "validated"
    assert calls["plan_section"] == 1
    assert calls["write_script"] == 1


def _sections(count: int = 4, status: str = "validated") -> list[AssemblySection]:
    sections = []
    for section_no in reversed(range(1, count + 1)):
        base = (section_no - 1) * 10
        questions = tuple(
            AssemblyQuestion(
                id=UUID(int=base + number + 1),
                number=base + number + 1,
                status=status,
            )
            for number in range(10)
        )
        section_id = UUID(int=100 + section_no)
        group = AssemblyGroup(id=UUID(int=200 + section_no), position=1, questions=questions)
        sections.append(
            AssemblySection(
                id=section_id,
                section_no=section_no,
                audio_id=UUID(int=300 + section_no),
                instructions="Answer the questions.",
                groups=(group,),
            )
        )
    return sections


def test_assemble_numbers_questions_one_to_forty_in_section_order() -> None:
    numbering = assign_question_numbers(_sections())

    assert sorted(numbering.values()) == list(range(1, 41))
    assert numbering[UUID(int=1)] == 1
    assert numbering[UUID(int=40)] == 40


def test_assemble_rejects_fewer_than_four_sections() -> None:
    with pytest.raises(ValueError, match="four sections"):
        assign_question_numbers(_sections(3))


def test_assemble_accepts_approved_questions() -> None:
    numbering = assign_question_numbers(_sections(status="approved"))

    assert sorted(numbering.values()) == list(range(1, 41))


@pytest.mark.parametrize("status", ["draft", "rejected"])
def test_assemble_rejects_draft_and_rejected_questions(status: str) -> None:
    with pytest.raises(ValueError, match="draft or rejected"):
        assign_question_numbers(_sections(status=status))


# ---------------------------------------------------------------- plan_section


@pytest.mark.parametrize("section_no", [1, 2, 3, 4])
def test_seed_blueprint_fits_the_section_group_limit(section_no: int) -> None:
    groups = plan_module.section_blueprint(section_no)["groups"]
    assert isinstance(groups, list)

    # R-STR-04: assemble refuses a section with more than 4 groups, so the plan must not
    # ask for more (mcq_single writes one group per question).
    assert 1 <= plan_module.planned_group_count(groups) <= 4
    # Nothing draws the picture yet, so a labelling group could not be answered.
    assert not any(group["type"].endswith("_labelling") for group in groups)


def test_blueprint_with_too_many_groups_fails_before_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blueprint = tmp_path / "blueprint.yaml"
    old_default = [
        {"type": "mcq_single", "count": 4},
        {"type": "matching", "count": 3},
        {"type": "plan_labelling", "count": 3},
    ]
    blueprint.write_text(
        json.dumps({"sections": {"2": {"target_duration_s": 300, "groups": old_default}}})
    )
    monkeypatch.setattr(plan_module, "_BLUEPRINT_FILE", blueprint)

    with pytest.raises(ValueError, match="6 question groups"):
        plan_module.plan_section(GenerationState(section_no=2))


def test_plan_section_picks_topic_and_accent_from_the_seed_lists() -> None:
    topics, accents = plan_module.topic_choices(3)

    picked = [
        plan_module.plan_section(GenerationState(section_no=3), rng=random.Random(seed))
        for seed in range(30)
    ]

    assert {state.topic for state in picked} <= set(topics)
    assert {state.accent_profile for state in picked} <= set(accents)
    assert len({state.topic for state in picked}) > 1
    assert len({state.accent_profile for state in picked}) > 1
    assert all(len(state.blueprint_slice) == 4 for state in picked)


def test_plan_section_keeps_a_given_topic_and_still_varies_the_accent() -> None:
    picked = [
        plan_module.plan_section(
            GenerationState(section_no=1, topic="  Library membership  "),
            rng=random.Random(seed),
        )
        for seed in range(30)
    ]

    assert {state.topic for state in picked} == {"Library membership"}
    assert len({state.accent_profile for state in picked}) > 1


def test_plan_section_does_not_replan_a_planned_state() -> None:
    planned = GenerationState(section_no=4, topic="Bees", accent_profile="british")

    replanned = plan_module.plan_section(planned, rng=random.Random(1))

    assert (replanned.topic, replanned.accent_profile) == ("Bees", "british")


# ---------------------------------------------------------------- check_script


def test_failed_script_check_routes_to_needs_human_without_audio() -> None:
    nodes, calls = _fake_nodes([True])
    del nodes["check_script"]  # use the real node
    graph = build_generation_graph(node_overrides=nodes)
    bad = _initial_state().model_copy(
        update={"script": Script(turns=[], speakers=[], planted_facts=[])}
    )

    result = graph.invoke(bad.model_dump(mode="json"))

    assert GenerationState.model_validate(result).status == "needs_human"
    assert calls["needs_human"] == 1
    assert calls["synthesize_audio"] == 0


# ---------------------------------------------------------------- database


@pytest.fixture
def connection() -> Iterator[Connection]:
    command.upgrade(Config("apps/api/alembic.ini"), "head")
    engine = database_engine()
    with engine.connect() as connection:
        outer = connection.begin()
        try:
            yield connection
        finally:
            outer.rollback()
    engine.dispose()


def _sessions(connection: Connection) -> Callable[[], Session]:
    # Commits inside the code under test release a savepoint; the fixture rolls back.
    return partial(Session, bind=connection, join_transaction_mode="create_savepoint")


def _planned(section_no: int = 1) -> GenerationState:
    return GenerationState(
        section_no=section_no,
        topic="Community centre membership enquiry",
        accent_profile="british",
        blueprint_slice=[{"type": "sentence_completion", "count": 10}],
    )


def _keyed_groups(sizes: list[int], section_no: int = 1) -> list[KeyedGroup]:
    number = (section_no - 1) * 10
    groups = []
    for size in sizes:
        questions = []
        for _ in range(size):
            number += 1
            questions.append(
                Question(
                    id=uuid4(),
                    number=number,
                    type=QuestionType.SENTENCE_COMPLETION,
                    prompt={"label": f"Item {number}"},
                    correct_answer="blue",
                    accepted_answers=["blue"],
                    evidence=Evidence(start_s=1.0, end_s=2.0, quote="blue"),
                    status="validated",
                )
            )
        group = QuestionGroup(
            id=uuid4(),
            type=QuestionType.SENTENCE_COMPLETION,
            instructions="Write ONE WORD ONLY.",
            word_limit=WordLimit(max_words=1),
            options=None,
            n_correct=None,
            image_key=None,
            template=None,
            questions=questions,
        )
        groups.append(KeyedGroup(group=group, validation={}, prompt_versions={"qgen": 1}))
    return groups


def _audio(sessions: Callable[[], Session]) -> UUID:
    with sessions() as session, session.begin():
        audio = Audio(
            storage_key="tests/graph.wav",
            duration_s=300.0,
            source="tts",
            speakers=[],
            qa_status="pending",
        )
        session.add(audio)
        session.flush()
        return audio.id


def _validated_state(sessions: Callable[[], Session]) -> GenerationState:
    return _planned().model_copy(
        update={
            "audio_id": _audio(sessions),
            "groups": _keyed_groups([6, 4]),
            "validation": _validation(True),
        }
    )


def test_save_to_bank_rejects_more_than_four_groups_before_writing() -> None:
    def no_session() -> Session:
        raise AssertionError("the group check must run before any database write")

    state = _planned().model_copy(
        update={
            "audio_id": uuid4(),
            "groups": _keyed_groups([2, 2, 2, 2, 2]),
            "validation": _validation(True),
        }
    )

    with pytest.raises(ValueError, match="1-4 question groups"):
        save_to_bank(state, session_factory=no_session, run_id=uuid4())


def test_save_to_bank_records_the_test_and_is_idempotent(connection: Connection) -> None:
    sessions = _sessions(connection)
    state = _validated_state(sessions)
    run_id = create_generation_run(state, sessions)

    first = save_to_bank(state, session_factory=sessions, run_id=run_id)
    # A crash after the commit but before the checkpoint makes resume run the node again.
    again = save_to_bank(state, session_factory=sessions, run_id=run_id)

    assert first.status == again.status == "validated"
    with sessions() as session:
        run = session.get(GenerationRun, run_id)
        assert run is not None and run.test_id is not None
        section_ids = session.scalars(select(Section.id).where(Section.test_id == run.test_id))
        assert len(section_ids.all()) == 1
        group_ids = [item.group.id for item in state.groups if isinstance(item, KeyedGroup)]
        saved_groups = session.scalar(
            select(func.count())
            .select_from(QuestionGroupRecord)
            .where(QuestionGroupRecord.id.in_(group_ids))
        )
        assert saved_groups == 2
    [line] = cli.run_lines(sessions, run_id)
    assert f"test_id={run.test_id}" in line
    assert "section_id=" in line and "section_id=-" not in line


@pytest.fixture
def saved_section_ids(connection: Connection) -> list[UUID]:
    sessions = _sessions(connection)
    audio_id = _audio(sessions)
    section_ids = []
    for section_no in (4, 2, 1, 3):
        state = _planned(section_no).model_copy(
            update={
                "audio_id": audio_id,
                "groups": _keyed_groups([4, 3, 2, 1], section_no),
                "validation": _validation(True),
            }
        )
        run_id = create_generation_run(state, sessions)
        save_to_bank(state, session_factory=sessions, run_id=run_id)
        with sessions() as session:
            run = session.get(GenerationRun, run_id)
            assert run is not None
            section_ids.append(
                session.scalars(select(Section.id).where(Section.test_id == run.test_id)).one()
            )

    return section_ids


def test_saved_sections_assemble_into_a_numbered_draft_test(
    connection: Connection, saved_section_ids: list[UUID]
) -> None:
    sessions = _sessions(connection)
    test_id = assemble_sections(sessions, saved_section_ids)

    with sessions() as session:
        test = session.get(ListeningTest, test_id)
        assert test is not None and test.status == "draft"
        numbers = session.scalars(
            select(QuestionRecord.number).where(QuestionRecord.test_id == test_id)
        ).all()
        assert sorted(numbers) == list(range(1, 41))


def _note_template(session: Session, group_id: UUID) -> str:
    ids = session.scalars(
        select(QuestionRecord.id)
        .where(QuestionRecord.group_id == group_id)
        .order_by(QuestionRecord.number)
    )
    return "**Notes**\n" + "\n".join(f"- Item {{{{Q:{qid}}}}}" for qid in ids)


def test_assembly_remaps_each_gap_to_its_copied_question(
    connection: Connection, saved_section_ids: list[UUID]
) -> None:
    sessions = _sessions(connection)
    with sessions() as session, session.begin():
        sources = session.scalars(
            select(QuestionGroupRecord).where(QuestionGroupRecord.section_id.in_(saved_section_ids))
        )
        for group in sources:
            group.type = QuestionType.NOTE_COMPLETION
            group.template = _note_template(session, group.id)

    test_id = assemble_sections(sessions, saved_section_ids)

    with sessions() as session:
        copies = session.scalars(
            select(QuestionGroupRecord).join(Section).where(Section.test_id == test_id)
        ).all()
        assert len(copies) == 16
        for group in copies:
            assert group.template == _note_template(session, group.id)
        for group in session.scalars(
            select(QuestionGroupRecord).where(QuestionGroupRecord.section_id.in_(saved_section_ids))
        ):
            assert group.template == _note_template(session, group.id)


def test_assembly_rejects_a_gap_from_another_group_atomically(
    connection: Connection, saved_section_ids: list[UUID]
) -> None:
    sessions = _sessions(connection)
    with sessions() as session, session.begin():
        first, second = session.scalars(
            select(QuestionGroupRecord)
            .where(QuestionGroupRecord.section_id == saved_section_ids[0])
            .order_by(QuestionGroupRecord.position)
            .limit(2)
        )
        first.type = QuestionType.NOTE_COMPLETION
        first.template = _note_template(session, second.id)
        before = session.scalar(select(func.count()).select_from(ListeningTest))

    with pytest.raises(ValueError, match="template_placeholder_ref"):
        assemble_sections(sessions, saved_section_ids)

    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(ListeningTest)) == before


def _usage(cost: str) -> LLMUsage:
    return LLMUsage(
        schema_name="Fake",
        model="fake",
        input_tokens=10,
        output_tokens=5,
        cost_usd=float(cost),
        request_ids=(),
        provider_calls=1,
        repaired=False,
    )


def test_run_cost_keeps_failed_node_spend_after_resume(connection: Connection) -> None:
    sessions = _sessions(connection)
    llm = FakeLLMClient()
    nodes, _ = _fake_nodes([True])
    fail_once = iter([True])

    def write_script(state: GenerationState) -> GenerationState:
        llm.usage_log.append(_usage("0.10"))
        return state

    def generate_questions(state: GenerationState) -> GenerationState:
        llm.usage_log.append(_usage("0.05"))
        if next(fail_once, False):
            raise RuntimeError("provider error after a paid call")
        return state

    nodes.update({"write_script": write_script, "generate_questions": generate_questions})
    graph = build_generation_graph(
        checkpointer=MemorySaver(), llm=llm, session_factory=sessions, node_overrides=nodes
    )
    run_id = create_generation_run(_planned(), sessions)
    config: RunnableConfig = {"configurable": {"thread_id": str(run_id)}}

    with pytest.raises(RuntimeError, match="paid call"):
        graph.invoke(_planned().model_dump(mode="json"), config=config)
    result = graph.invoke(None, config=config)

    assert GenerationState.model_validate(result).status == "validated"
    with sessions() as session:
        run = session.get(GenerationRun, run_id)
        assert run is not None
        # 0.10 script + 0.05 failed attempt + 0.05 successful retry.
        assert run.cost_usd == Decimal("0.20")
        assert run.status == "validated"


def test_run_lock_refuses_a_second_holder() -> None:
    engine = database_engine()
    run_id = uuid4()
    try:
        # Entered left to right: the first lock is held when the second one is tried.
        with run_lock(engine, run_id), pytest.raises(RunLockedError), run_lock(engine, run_id):
            pass
        with run_lock(engine, run_id):
            pass  # released when the first holder finished
    finally:
        engine.dispose()


def test_resume_refuses_a_run_another_process_holds() -> None:
    def no_session() -> Session:
        raise AssertionError("resume must not touch the run while it is locked")

    engine = database_engine()
    run_id = uuid4()
    graph = build_generation_graph(node_overrides=_fake_nodes([True])[0])
    try:
        with run_lock(engine, run_id), pytest.raises(RunLockedError):
            resume_generation(graph, run_id, no_session, engine=engine)
    finally:
        engine.dispose()


def test_run_generation_reports_the_run_id_before_a_failure(connection: Connection) -> None:
    sessions = _sessions(connection)
    nodes, _ = _fake_nodes([True])

    def broken(_: GenerationState) -> GenerationState:
        raise RuntimeError("audio provider down")

    nodes["write_script"] = broken
    graph = build_generation_graph(
        checkpointer=MemorySaver(), session_factory=sessions, node_overrides=nodes
    )
    announced: list[UUID] = []
    engine = database_engine()
    try:
        with pytest.raises(RuntimeError, match="provider down"):
            run_generation(graph, _planned(), sessions, engine=engine, on_start=announced.append)
    finally:
        engine.dispose()

    [run_id] = announced
    with sessions() as session:
        run = session.get(GenerationRun, run_id)
        assert run is not None and run.status == "failed"


# ---------------------------------------------------------------- CLI


def test_cli_refuses_to_generate_before_audio_nodes_exist(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def unexpected() -> None:
        raise AssertionError("no database or LLM work may start")

    monkeypatch.setattr(cli, "UNAVAILABLE_NODES", ("synthesize_audio",))
    monkeypatch.setattr(cli, "database_engine", unexpected)
    monkeypatch.setattr(cli, "create_llm_client", unexpected)

    assert cli.main(["section", "--number", "1"]) == 2
    assert cli.main(["resume", str(uuid4())]) == 2
    assert "synthesize_audio" in capsys.readouterr().err


def test_cli_section_ids_accept_spaces_and_commas() -> None:
    ids = [uuid4() for _ in range(4)]

    parsed = cli.section_ids([f"{ids[0]},{ids[1]}", str(ids[2]), f"{ids[3]},"])

    assert parsed == ids


def test_a_retry_rewrites_and_keys_only_the_rejected_groups() -> None:
    """A group that passed goes through the question and key nodes unchanged."""
    passed, rejected = _keyed_groups([6, 4])
    rejected.group.questions[0].status = "draft"
    kind = "sentence_completion"
    transcript = Transcript(
        audio_id=uuid4(),
        source="script_aligned",
        segments=[
            Segment(
                start_s=0, end_s=5, speaker="Mia", text="Please bring the blue folder.", words=[]
            )
        ],
    )
    state = _planned().model_copy(
        update={
            "transcript": transcript,
            "blueprint_slice": [{"type": kind, "count": 6}, {"type": kind, "count": 4}],
            "groups": [passed, rejected],
            "validation": _validation(False),
        }
    )
    written = {
        "type": kind,
        "instructions": rejected.group.instructions,
        "word_limit": {"max_words": 1, "allow_number": False},
        "questions": [{"prompt": {"label": "Colour of the folder"}, "correct_answer": "blue"}] * 4,
    }
    key = {"correct_answer": "blue", "quote": "the blue folder", "difficulty": 1}
    fake = FakeLLMClient(
        {
            "GeneratedGroups": {"groups": [written]},
            "GroupKeys": {"questions": [{"number": n, **key} for n in range(7, 11)]},
        }
    )

    drafted = _generate_questions_node(state, llm=fake, model="writer")
    keyed = _extract_keys_node(drafted, llm=fake, model="writer")

    assert [call.schema_name for call in fake.calls] == ["GeneratedGroups", "GroupKeys"]
    assert keyed.groups[0] == passed
    assert isinstance(keyed.groups[1], KeyedGroup)
    assert [q.number for q in keyed.groups[1].group.questions] == [7, 8, 9, 10]
