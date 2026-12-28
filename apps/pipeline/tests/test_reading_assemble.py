"""Bank writes, assembly and the live runner's recovery on a scratch PostgreSQL database (R-23)."""

import importlib.util
import os
import threading
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from time import monotonic, sleep
from types import ModuleType
from typing import TYPE_CHECKING, Any
from unittest.mock import Mock
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import assemble_reading as assembly
import cli
import pytest
from alembic import command
from alembic.config import Config
from assemble_reading import AssemblyError, assemble_reading
from graphs.reading_generation import STEPS, build_reading_graph
from langchain_core.runnables import RunnableConfig
from reading_models import DraftGroup, ReadingGenerationState, SolverValidation
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from listening_core.db.models import GenerationRun, ListeningTest, Passage, Question, Section
from listening_core.db.models import QuestionGroup as GroupRecord
from listening_core.db.session import database_engine
from listening_core.llm.client import StructuredLLM
from listening_core.schemas.question_bank import (
    TEMPLATE_PLACEHOLDER,
    Option,
    QuestionGroup,
    QuestionType,
    TextEvidence,
    WordLimit,
)
from listening_core.schemas.question_bank import Question as BankQuestion
from listening_core.schemas.reading import ExamType, Paragraph, PassageText

if TYPE_CHECKING:
    from reading import NODE_REGISTRY
    from reading.check_passage import CheckedPassage
    from reading.extract_keys_evidence import KeyedGroup
    from reading.save_to_bank import save_to_bank
else:
    from nodes.reading import NODE_REGISTRY
    from nodes.reading.check_passage import CheckedPassage
    from nodes.reading.extract_keys_evidence import KeyedGroup
    from nodes.reading.save_to_bank import save_to_bank

Sessions = sessionmaker[Session]
TABLES = (Passage, ListeningTest, Section, GroupRecord, Question)
COUNTS = {1: 13, 2: 13, 3: 14}
STATEMENT_KEYS = ("TRUE", "FALSE", "NOT_GIVEN")


# --------------------------------------------------------------------------- fixtures


@pytest.fixture(scope="module")
def database() -> Iterator[Sessions]:
    """A migrated database of its own: the concurrency tests need real commits."""
    if "DATABASE_URL" not in os.environ:
        pytest.skip("needs PostgreSQL")
    admin = database_engine().execution_options(isolation_level="AUTOCOMMIT")
    name = f"reading_bank_{uuid4().hex}"
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    with pytest.MonkeyPatch.context() as patch:
        url = admin.url.set(drivername="postgresql", database=name)
        patch.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
        engine = database_engine()
        try:
            command.upgrade(Config("apps/api/alembic.ini"), "head")
            yield sessionmaker(engine, expire_on_commit=False)
        finally:
            engine.dispose()
            with admin.connect() as connection:
                connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
            admin.dispose()


@pytest.fixture
def sessions(database: Sessions) -> Sessions:
    with database.begin() as session:
        session.execute(text("TRUNCATE tests, passages, generation_runs CASCADE"))
    return database


def _state(
    exam: ExamType = "academic",
    section_no: int = 1,
    *,
    topic: str = "Harbour walks",
    words: int = 800,
    count: int | None = None,
) -> ReadingGenerationState:
    """A section as it leaves the solver: a template group and one statement group."""
    quote = "The harbour opens on Monday."
    n_texts = 2 if exam == "general" and section_no < 3 else 1
    size = words // n_texts
    texts = [
        PassageText(
            heading=f"Part {label}",
            paragraphs=[Paragraph(label=label, text=quote + " walk" * (size - 5))],
        )
        for label in "AB"[:n_texts]
    ]
    evidence = TextEvidence(
        paragraph="A", start_char=0, end_char=len(quote), quote=quote, role="supports"
    )
    gaps = [
        BankQuestion(
            id=uuid4(),
            number=None,
            type=QuestionType.SUMMARY_COMPLETION,
            prompt={"label": f"Gap {i}"},
            correct_answer="harbour",
            accepted_answers=["harbour"],
            evidence=evidence,
            status="validated",
        )
        for i in range(3)
    ]
    statements = [
        BankQuestion(
            id=uuid4(),
            number=None,
            type=QuestionType.TRUE_FALSE_NOT_GIVEN,
            prompt={"statement": f"Statement {i}"},
            correct_answer=STATEMENT_KEYS[i % 3],
            evidence=evidence,
            distractor_note="Not stated.",
            status="validated",
        )
        for i in range((count or COUNTS[section_no]) - len(gaps))
    ]
    common: dict[str, Any] = {"n_correct": None, "image_key": None}
    groups: list[DraftGroup | QuestionGroup] = [
        KeyedGroup(
            id=uuid4(),
            type=QuestionType.SUMMARY_COMPLETION,
            instructions="Complete the summary.",
            word_limit=WordLimit(max_words=2),
            options=None,
            template=" and ".join(f"{{{{Q:{q.id}}}}}" for q in gaps),
            questions=gaps,
            validation={gaps[0].id: {"notes": ["Dropped 'port'."]}},
            prompt_versions={"keys_evidence": 1},
            **common,
        ),
        KeyedGroup(
            id=uuid4(),
            type=QuestionType.TRUE_FALSE_NOT_GIVEN,
            instructions="Judge each statement.",
            word_limit=None,
            options=[Option(key=key, text=key.title()) for key in STATEMENT_KEYS],
            template=None,
            questions=statements,
            **common,
        ),
    ]
    return ReadingGenerationState(
        exam_type=exam,
        section_no=section_no,
        topic=topic,
        blueprint_slice=[{"type": g.type.value, "count": len(g.questions)} for g in groups],
        passage=CheckedPassage(
            id=uuid5(NAMESPACE_URL, f"{exam}/{section_no}/{topic}/{words}"),
            exam_type=exam,
            section_no=section_no,
            title=topic,
            topic=topic,
            texts=texts,
            word_count=words,
        ),
        groups=groups,
        validation=SolverValidation(passed=True),
        retry_count=1,
    )


def _save(sessions: Sessions, state: ReadingGenerationState) -> UUID:
    """Save through the real node and return the new section ID."""
    run_id = uuid4()
    save_to_bank(state, session_factory=sessions, run_id=run_id)
    with sessions() as session:
        run = session.get_one(GenerationRun, run_id)
        return session.scalars(select(Section.id).where(Section.test_id == run.test_id)).one()


def _saved(sessions: Sessions, exam: ExamType = "academic", topic: str = "Walks") -> list[UUID]:
    return [_save(sessions, _state(exam, n, topic=topic)) for n in (1, 2, 3)]


def _row_counts(sessions: Sessions) -> list[int | None]:
    with sessions() as session:
        return [session.scalar(select(func.count()).select_from(table)) for table in TABLES]


def _questions(session: Session, test_id: UUID) -> Sequence[Question]:
    return session.scalars(
        select(Question).where(Question.test_id == test_id).order_by(Question.number)
    ).all()


def _rules(error: AssemblyError) -> set[str]:
    assert all(item.startswith("[") for item in error.errors), error.errors
    return {item[1 : item.index("]")] for item in error.errors}


# --------------------------------------------------------------------------- save_to_bank


def test_save_stores_the_section_once(sessions: Sessions) -> None:
    state, run_id = _state("general", 2), uuid4()
    with sessions.begin() as session:  # as batches create it; the column default is Listening
        session.add(
            GenerationRun(
                id=run_id,
                section_no=2,
                topic="",
                state={},
                status="running",
                retries=0,
                cost_usd=Decimal("0.30"),
            )
        )

    first = save_to_bank(state, session_factory=sessions, run_id=run_id)
    # A crash after the commit but before the checkpoint makes resume run the node again.
    again = save_to_bank(state, session_factory=sessions, run_id=run_id)

    assert first.status == again.status == "validated"
    assert _row_counts(sessions) == [1, 1, 1, 2, 13]
    with sessions() as session:
        run = session.get_one(GenerationRun, run_id)
        assert (run.module, run.status, run.retries) == ("reading", "validated", 1)
        assert (run.topic, run.cost_usd) == (state.topic, Decimal("0.30"))
        assert ReadingGenerationState.model_validate(run.state | {"groups": [], "passage": None})
        assert run.test_id is not None
        test = session.get_one(ListeningTest, run.test_id)
        assert (test.module, test.exam_type, test.status) == ("reading", "general", "draft")
        section = session.scalars(select(Section)).one()
        assert section.audio_id is None and state.passage is not None
        assert section.instructions == "Read the texts and answer questions 14-26."
        passage = session.get_one(Passage, section.passage_id)
        assert (passage.status, passage.exam_type, passage.section_no) == (
            "validated",
            "general",
            2,
        )
        assert passage.texts == [t.model_dump() for t in state.passage.texts]
        questions = _questions(session, test.id)
        assert [q.number for q in questions] == list(range(14, 27))
        assert {q.status for q in questions} == {"validated"}
        assert questions[0].validation == {"notes": ["Dropped 'port'."]}
        assert questions[0].prompt_versions == {"keys_evidence": 1}


def test_save_creates_a_missing_run_row(sessions: Sessions) -> None:
    run_id = uuid4()
    save_to_bank(_state(), session_factory=sessions, run_id=run_id)
    with sessions() as session:
        run = session.get_one(GenerationRun, run_id)
        assert run.module == "reading" and run.test_id is not None


def test_failed_save_leaves_nothing_and_can_be_repeated(sessions: Sessions) -> None:
    blocker, state = _state(topic="First"), _state(topic="Second")
    _save(sessions, blocker)
    # The last insert of the transaction hits an existing question ID.
    group, taken = state.groups[-1], blocker.groups[-1].questions[-1].id
    original, group.questions[-1].id = group.questions[-1].id, taken
    before, run_id = _row_counts(sessions), uuid4()

    with pytest.raises(IntegrityError):
        save_to_bank(state, session_factory=sessions, run_id=run_id)
    assert _row_counts(sessions) == before
    with sessions() as session:
        assert session.get(GenerationRun, run_id) is None

    group.questions[-1].id = original
    save_to_bank(state, session_factory=sessions, run_id=run_id)
    assert _row_counts(sessions) == [2, 2, 2, 4, 26]


def test_two_processes_save_one_run_once(sessions: Sessions) -> None:
    state, run_id, barrier = _state(), uuid4(), threading.Barrier(2)

    def save(_: int) -> str:
        barrier.wait(timeout=10)
        return save_to_bank(state, session_factory=sessions, run_id=run_id).status

    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(save, range(2))) == ["validated", "validated"]
    assert _row_counts(sessions) == [1, 1, 1, 2, 13]


def test_equal_passage_is_refused_unless_its_draft_was_deleted(sessions: Sessions) -> None:
    section_id = _save(sessions, _state())
    with pytest.raises(ValueError, match=f"already in the bank as section {section_id}"):
        _save(sessions, _state())
    with sessions.begin() as session:
        session.execute(text("DELETE FROM tests"))
    _save(sessions, _state())
    assert _row_counts(sessions) == [1, 1, 1, 2, 13]


def _unvalidated(state: ReadingGenerationState) -> None:
    question = state.groups[0].questions[0]
    assert isinstance(question, BankQuestion)
    question.status = "draft"


def _rejected(state: ReadingGenerationState) -> None:
    state.validation = SolverValidation(passed=False)


def _short(state: ReadingGenerationState) -> None:
    state.groups = state.groups[:1]


def _empty(state: ReadingGenerationState) -> None:
    state.passage, state.groups = None, []


def _wrong_section(state: ReadingGenerationState) -> None:
    state.section_no = 2


@pytest.mark.parametrize(
    ("spoil", "message"),
    [
        (_unvalidated, "validated questions"),
        (_rejected, "passed solver validation"),
        (_short, r"\[question_count\]"),
        (_empty, "checked passage"),
        (_wrong_section, "same exam type and section"),
    ],
)
def test_save_refuses_an_unfinished_section(
    spoil: Callable[[ReadingGenerationState], None], message: str
) -> None:
    state = _state()
    spoil(state)
    never = Mock(side_effect=AssertionError("the database must not be used"))
    with pytest.raises(ValueError, match=message):
        save_to_bank(state, session_factory=never, run_id=uuid4())


# --------------------------------------------------------------------------- assemble


@pytest.mark.parametrize("exam", ["academic", "general"])
def test_three_sections_become_one_draft(sessions: Sessions, exam: ExamType) -> None:
    ids = _saved(sessions, exam)
    with sessions() as session:
        before = {
            q.id: (q.number, q.test_id, q.updated_at) for q in session.scalars(select(Question))
        }

    test_id = assemble_reading(sessions, [ids[2], ids[0], ids[1]])

    assert _row_counts(sessions) == [3, 4, 6, 12, 80]
    with sessions() as session:
        test = session.get_one(ListeningTest, test_id)
        assert (test.module, test.exam_type, test.status) == ("reading", exam, "draft")
        questions = _questions(session, test_id)
        assert [q.number for q in questions] == list(range(1, 41))
        assert {q.status for q in questions} == {"validated"}
        first = 1
        passages = set()
        rows = session.scalars(
            select(Section).where(Section.test_id == test_id).order_by(Section.section_no)
        ).all()
        for section, size in zip(rows, (13, 13, 14), strict=True):
            passage = session.get_one(Passage, section.passage_id)
            passages.add(passage.id)
            # What the admin publish check (R-38) requires of each section.
            assert (passage.exam_type, passage.section_no) == (exam, section.section_no)
            groups = session.scalars(
                select(GroupRecord)
                .where(GroupRecord.section_id == section.id)
                .order_by(GroupRecord.position)
            ).all()
            by_group = [[q for q in questions if q.group_id == group.id] for group in groups]
            numbers = [q.number for group in by_group for q in group]
            assert numbers == list(range(first, first + size))
            first += size
            # A copied template must name the copied questions, in the same order.
            placeholders = TEMPLATE_PLACEHOLDER.findall(groups[0].template or "")
            assert placeholders == [str(q.id) for q in by_group[0]]
        assert [s.section_no for s in rows] == [1, 2, 3] and len(passages) == 3
        for question_id, values in before.items():
            source = session.get_one(Question, question_id)
            assert (source.number, source.test_id, source.updated_at) == values


def test_wrong_selections_are_rejected_with_rule_ids(sessions: Sessions) -> None:
    one, two, three = _saved(sessions)
    general = _save(sessions, _state("general", 2))
    second = _save(sessions, _state(section_no=1, topic="Another"))
    short = _save(sessions, _state(section_no=1, topic="Short", words=300))
    long = _save(sessions, _state(section_no=3, topic="Long", words=1500))
    before = _row_counts(sessions)
    cases = [
        ([one, two], {"reading_three_sections", "reading_section_numbers", "question_count"}),
        ([one, general, three], {"passage_exam_type_match"}),
        ([one, second, three], {"reading_section_numbers"}),
        ([short, two, three], {"passage_words"}),
        ([one, two, long], {"passage_words"}),
        ([one, two, uuid4()], {"section_not_found", "reading_section_numbers", "question_count"}),
        ([one, one, two], {"section_already_used", "reading_section_numbers", "question_count"}),
        # Every broken rule is listed, not only the first one.
        ([short, general, three], {"passage_exam_type_match", "passage_words"}),
    ]
    for ids, rules in cases:
        with pytest.raises(AssemblyError) as error:
            assemble_reading(sessions, ids)
        assert _rules(error.value) == rules
    assert _row_counts(sessions) == before


def test_broken_rows_are_rejected_with_rule_ids(sessions: Sessions) -> None:
    ids = _saved(sessions)
    updates = {
        "section_not_validated": "UPDATE questions SET status = 'rejected' WHERE number = 1",
        "passage_section_match": "UPDATE passages SET section_no = 2 WHERE section_no = 1",
        "question_count": "DELETE FROM questions WHERE number = 40",
        "evidence_kind": "UPDATE questions SET evidence = "
        """'{"start_s": 1, "end_s": 2, "quote": "x"}' WHERE number = 20""",
    }
    for rule, statement in updates.items():
        with sessions.begin() as session:
            session.execute(text(statement))
        with pytest.raises(AssemblyError) as error:
            assemble_reading(sessions, ids)
        assert rule in _rules(error.value)
    assert _rules(error.value) == set(updates)


def test_a_used_section_is_never_assembled_again(sessions: Sessions) -> None:
    ids = _saved(sessions)
    spare = _saved(sessions, topic="Spare")
    test_id = assemble_reading(sessions, ids)
    with sessions.begin() as session:
        copies = list(session.scalars(select(Section.id).where(Section.test_id == test_id)))
        session.get_one(ListeningTest, test_id).status = "published"
        published = [(q.id, q.updated_at) for q in _questions(session, test_id)]
    before = _row_counts(sessions)

    for selection in (ids, copies, [ids[0], *spare[1:]], [*spare[:2], ids[2]]):
        with pytest.raises(AssemblyError) as error:
            assemble_reading(sessions, selection)
        assert "section_already_used" in _rules(error.value)

    assert _row_counts(sessions) == before
    with sessions() as session:
        assert [(q.id, q.updated_at) for q in _questions(session, test_id)] == published


def test_competing_assemblies_use_a_section_once(sessions: Sessions) -> None:
    shared, *rest = _saved(sessions)
    _, *others = _saved(sessions, topic="Others")

    def blocked() -> bool:
        with sessions() as session:
            return bool(
                session.scalar(
                    text(
                        "SELECT count(*) FROM pg_stat_activity "
                        "WHERE datname = current_database() AND wait_event_type = 'Lock'"
                    )
                )
            )

    with ThreadPoolExecutor(1) as pool:
        with sessions.begin() as first:  # not committed yet when the second one starts
            nested = sessionmaker(first.connection(), join_transaction_mode="create_savepoint")
            test_id = assemble_reading(nested, [shared, *rest])
            second = pool.submit(assemble_reading, sessions, [shared, *others])
            deadline = monotonic() + 20
            while not blocked():
                assert monotonic() < deadline and not second.done(), "it must wait for the first"
                sleep(0.02)
        with pytest.raises(AssemblyError) as error:
            second.result(timeout=20)
    assert _rules(error.value) == {"section_already_used"}
    with sessions() as session:
        assert session.get(ListeningTest, test_id) is not None
    assert _row_counts(sessions) == [6, 7, 9, 18, 120]


def test_failed_assembly_leaves_nothing(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = _saved(sessions)
    before = _row_counts(sessions)
    with monkeypatch.context() as patch:
        # The final schema check runs after all rows are written. Keep the old placeholders.
        patch.setattr(assembly, "_with_new_ids", lambda template, _: template)
        with pytest.raises(AssemblyError) as error:
            assemble_reading(sessions, ids)
    assert _rules(error.value) == {"template_placeholder_ref"}
    assert _row_counts(sessions) == before
    assemble_reading(sessions, ids)


def test_assemble_command(sessions: Sessions, capsys: pytest.CaptureFixture[str]) -> None:
    ids = [str(section_id) for section_id in _saved(sessions)]
    assert cli.main(["reading", "assemble", "--sections", *ids[:2]]) == 1
    assert "[reading_three_sections]" in capsys.readouterr().err
    assert cli.main(["reading", "assemble", "--sections", ",".join(ids[:2]), ids[2]]) == 0
    test_id = capsys.readouterr().out.split()[0].removeprefix("test_id=")
    with sessions() as session:
        assert session.get_one(ListeningTest, UUID(test_id)).module == "reading"
    with pytest.raises(SystemExit) as error:
        cli.main(["reading", "assemble", "--sections", "one"])
    assert error.value.code == 2


def test_fake_section_command_saves_nothing(
    sessions: Sessions, capsys: pytest.CaptureFixture[str]
) -> None:
    args = ["reading", "section", "--fake", "--exam-type", "academic", "--section", "1"]
    assert cli.main(args) == 0
    assert "status=validated" in capsys.readouterr().out
    assert _row_counts(sessions) == [0, 0, 0, 0, 0]


# --------------------------------------------------------------------------- paid runs


def test_a_run_that_cannot_save_stops_before_paying(monkeypatch: pytest.MonkeyPatch) -> None:
    llm = Mock(spec=StructuredLLM)
    with pytest.raises(ValueError, match="needs session_factory"):
        build_reading_graph(llm=llm)
    build_reading_graph(llm=llm, interrupt_before=["save_to_bank"])  # a preview never saves

    planned = Mock()
    monkeypatch.setitem(NODE_REGISTRY, "plan_passage", lambda state: planned(state))
    graph = build_reading_graph(llm=llm, session_factory=Mock())
    config: RunnableConfig = {"configurable": {"thread_id": "reading:not-a-run"}}
    with pytest.raises(ValueError, match="generation run UUID"):
        graph.invoke(ReadingGenerationState(exam_type="academic", section_no=1), config)
    planned.assert_not_called()


class LiveRun:
    """The live runner with paid nodes replaced by one node that counts its calls."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.paid = 0
        self.solver_error: Exception | None = None
        for name in ("CI", "GITHUB_ACTIONS"):
            monkeypatch.delenv(name, raising=False)
        for name in ("LLM_API_KEY", "LLM_PROVIDER", "LLM_MODEL_GENERATOR", "LLM_MODEL_VALIDATOR"):
            monkeypatch.setenv(name, "fake")
        monkeypatch.setenv("LLM_DAILY_BUDGET_USD", "1")

        def write(state: ReadingGenerationState) -> ReadingGenerationState:
            self.paid += 1
            return _state(state.exam_type, state.section_no)

        def solve(state: ReadingGenerationState) -> ReadingGenerationState:
            if self.solver_error:
                raise self.solver_error
            return state

        for name in STEPS:
            monkeypatch.setitem(NODE_REGISTRY, name, lambda state: state)
        monkeypatch.setitem(NODE_REGISTRY, "write_passage", write)
        monkeypatch.setitem(NODE_REGISTRY, "validate_solver", solve)
        self.script = self._load()
        client = Mock(usage_log=[], total_cost_usd=0.25)
        monkeypatch.setattr(self.script, "load_llm_settings", Mock())
        monkeypatch.setattr(self.script, "create_llm_client", Mock(return_value=client))

    @staticmethod
    def _load() -> ModuleType:
        path = "apps/pipeline/scripts/reading_live_run.py"
        spec = importlib.util.spec_from_file_location("reading_live_run", path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def __call__(self, *args: str) -> int:
        code: int = self.script.main(list(args))
        return code


NEW_RUN = ("--exam-type", "academic", "--section", "1")


def test_live_run_saves_and_prints_the_section(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    live = LiveRun(monkeypatch)
    assert live(*NEW_RUN) == 0
    assert _row_counts(sessions) == [0, 0, 0, 0, 0]  # a preview saves nothing
    capsys.readouterr()

    assert live(*NEW_RUN, "--save") == 0
    with sessions() as session:
        run = session.scalars(select(GenerationRun)).one()
        section = session.scalars(select(Section)).one()
        assert (run.module, run.status, run.cost_usd) == ("reading", "validated", Decimal("0.25"))
    out = capsys.readouterr().out
    assert f"run_id={run.id}" in out and f"section_id={section.id}" in out


@pytest.mark.parametrize("failure", ["save", "solver"])
def test_live_run_resumes_without_paying_again(
    sessions: Sessions,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    failure: str,
) -> None:
    live = LiveRun(monkeypatch)
    with monkeypatch.context() as patch:
        if failure == "save":
            down = Mock(side_effect=RuntimeError("connection lost"))
            patch.setitem(NODE_REGISTRY, "save_to_bank", lambda state: down(state))
        else:
            live.solver_error = RuntimeError("connection lost")
        with pytest.raises(RuntimeError, match="connection lost"):
            live(*NEW_RUN, "--save")
    live.solver_error = None
    with sessions() as session:
        run = session.scalars(select(GenerationRun)).one()
        assert (run.status, run.topic, run.test_id) == ("failed", "Harbour walks", None)
    assert f"--resume {run.id}" in capsys.readouterr().err

    assert live("--resume", str(run.id)) == 0
    assert live("--resume", str(run.id)) == 0  # already saved: only reports it again
    assert live.paid == 1
    assert _row_counts(sessions) == [1, 1, 1, 2, 13]
    with sessions() as session:
        saved = session.get_one(GenerationRun, run.id)
        assert saved.status == "validated" and saved.cost_usd == Decimal("0.75")
        assert saved.test_id is not None
        # The checkpoint kept the reports and prompt versions of the paid questions.
        question = _questions(session, saved.test_id)[0]
        assert question.validation == {"notes": ["Dropped 'port'."]}
        assert question.prompt_versions == {"keys_evidence": 1}
    assert live("--resume", str(uuid4())) == 1


def test_live_run_checks_the_bank_before_paying(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = LiveRun(monkeypatch)
    broken = Mock(side_effect=RuntimeError("no generation_runs table"))
    monkeypatch.setattr(live.script, "_create_run", broken)
    with pytest.raises(RuntimeError, match="generation_runs"):
        live(*NEW_RUN, "--save")
    assert live.paid == 0


def test_live_run_needs_a_new_section_or_a_run_id() -> None:
    script = LiveRun._load()
    for args in ([], ["--section", "1"], [*NEW_RUN, "--resume", str(uuid4())]):
        with pytest.raises(SystemExit) as error:
            script.main(args)
        assert error.value.code == 2
