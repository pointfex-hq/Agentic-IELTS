"""Tests for the Reading passage plan and seed blueprint (R-15)."""

import json
import random
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from graphs.reading_generation import build_reading_graph
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import ValidationError
from reading_models import PassageDraft, PassagePlan, ReadingGenerationState, SolverValidation

from listening_core.config import load_llm_settings
from listening_core.llm.fake import FakeLLMClient, FakeLLMMissingResponseError
from listening_core.reading.passage_rules import word_range
from listening_core.schemas.reading import ExamType, Paragraph, PassageText

if TYPE_CHECKING:
    from reading import NODE_REGISTRY
    from reading.generate_questions import single_groups
    from reading.plan_passage import load_reading_blueprint, load_reading_topics, plan_passage
else:
    from nodes.reading import NODE_REGISTRY
    from nodes.reading.generate_questions import single_groups
    from nodes.reading.plan_passage import (
        load_reading_blueprint,
        load_reading_topics,
        plan_passage,
    )

BLUEPRINT = Path(__file__).resolve().parents[1] / "seed" / "reading_blueprint.yaml"
EXAMS: tuple[ExamType, ...] = ("academic", "general")
ALL_SECTIONS = [(exam, section) for exam in EXAMS for section in (1, 2, 3)]


def _fact_sheet(claim_count: int = 14) -> dict[str, Any]:
    return {
        "claims": [
            {"id": f"c{i}", "text": f"Atomic claim number {i}.", "kind": "detail"}
            for i in range(1, claim_count + 1)
        ],
        "planned_absent": [
            "The project ended in 1905.",
            "Only one community supported it.",
            "Costs always remained unchanged.",
            "The discovery happened at sea.",
        ],
        "forbidden_terms": ["Silver Ridge", "Northmere", "Protocol Z"],
    }


def _fake(**responses: Any) -> FakeLLMClient:
    return FakeLLMClient({"FactSheet": _fact_sheet(), **responses})


def _state(exam_type: ExamType = "academic", section_no: int = 1) -> ReadingGenerationState:
    return ReadingGenerationState(exam_type=exam_type, section_no=section_no)


def _section_topics(exam_type: ExamType, section_no: int) -> list[str]:
    return [t.topic for t in load_reading_topics()[exam_type] if t.section == section_no]


def test_default_reading_blueprint_accepts_every_section() -> None:
    blueprint = load_reading_blueprint()
    assert set(blueprint) == set(EXAMS)
    for exam_type, section_no in ALL_SECTIONS:
        section = blueprint[exam_type][str(section_no)]
        assert (
            sum(group["count"] for group in section["groups"]) == {1: 13, 2: 13, 3: 14}[section_no]
        )
        # The target the planner sees is the range check_passage enforces.
        assert section["word_target"] == word_range(exam_type, section_no)


def test_seed_topics_are_unique_and_cover_every_section() -> None:
    topics = load_reading_topics()
    assert len(topics["academic"]) >= 30 and len(topics["general"]) >= 20
    names = [entry.topic.casefold() for exam in EXAMS for entry in topics[exam]]
    assert len(set(names)) == len(names)
    assert all(_section_topics(exam, section) for exam, section in ALL_SECTIONS)


def _changed_blueprint(tmp_path: Path, groups: list[dict[str, object]]) -> Path:
    payload = json.loads(BLUEPRINT.read_text(encoding="utf-8"))
    payload["academic"]["1"]["groups"] = groups
    path = tmp_path / "reading_blueprint.yaml"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_blueprint_rejects_wrong_section_sum(tmp_path: Path) -> None:
    path = _changed_blueprint(tmp_path, [{"type": "true_false_not_given", "count": 12}])
    with pytest.raises(ValueError, match="must sum to 13"):
        load_reading_blueprint(path)


@pytest.mark.parametrize(
    "listening_type",
    ["form_completion", "matching", "map_labelling", "plan_labelling", "diagram_labelling"],
)
def test_blueprint_rejects_listening_only_types(tmp_path: Path, listening_type: str) -> None:
    path = _changed_blueprint(tmp_path, [{"type": listening_type, "count": 13}])
    with pytest.raises(ValueError, match="Listening-only"):
        load_reading_blueprint(path)


@pytest.mark.parametrize(("exam_type", "section_no"), ALL_SECTIONS)
def test_plan_passage_returns_valid_plan_for_all_sections(
    exam_type: ExamType, section_no: int
) -> None:
    llm = _fake()
    planned = plan_passage(_state(exam_type, section_no), llm=llm)

    section = load_reading_blueprint()[exam_type][str(section_no)]
    assert planned.plan is not None and planned.fact_sheet is not None
    assert planned.plan.exam_type == exam_type
    assert planned.topic == planned.plan.topic
    assert planned.topic in _section_topics(exam_type, section_no)
    assert planned.plan.word_target == word_range(exam_type, section_no)
    assert planned.blueprint_slice == planned.plan.blueprint_slice == section["groups"]
    assert single_groups(planned.blueprint_slice)  # generate_questions accepts the slice
    assert ReadingGenerationState.model_validate_json(planned.model_dump_json()) == planned

    assert llm.last_call.model == load_llm_settings().model_generator
    assert planned.topic in llm.last_call.user and planned.plan.genre in llm.last_call.user
    assert "$" not in llm.last_call.user


@pytest.mark.parametrize(("exam_type", "section_no"), ALL_SECTIONS)
def test_chained_runs_use_every_topic_once_then_start_again(
    exam_type: ExamType, section_no: int
) -> None:
    topics = _section_topics(exam_type, section_no)
    state = _state(exam_type, section_no)
    chosen: list[str] = []
    for _ in range(2 * len(topics)):
        # Each run gets the state of the one before it, as saved to JSON.
        state = plan_passage(
            ReadingGenerationState.model_validate_json(state.model_dump_json()), llm=_fake()
        )
        chosen.append(state.topic)
    assert sorted(chosen[: len(topics)]) == sorted(topics)
    assert chosen[len(topics) :] == chosen[: len(topics)]


@pytest.mark.parametrize("exam_type", EXAMS)
def test_chained_full_tests_repeat_no_topic_while_every_section_has_one(
    exam_type: ExamType,
) -> None:
    rounds = min(len(_section_topics(exam_type, section)) for section in (1, 2, 3))
    for first in _section_topics(exam_type, 1):
        state = _state(exam_type).model_copy(update={"topic": first})
        chosen: list[str] = []
        for section_no in (1, 2, 3) * rounds:
            state = plan_passage(state.model_copy(update={"section_no": section_no}), llm=_fake())
            assert state.topic in _section_topics(exam_type, section_no)
            chosen.append(state.topic)
        assert len(set(chosen)) == 3 * rounds


def test_a_given_topic_is_used_and_an_unknown_one_is_rejected() -> None:
    first, second = _section_topics("academic", 2)[:2]
    planned = plan_passage(_state("academic", 2).model_copy(update={"topic": first}), llm=_fake())
    assert planned.topic == first
    # Also on a state that an earlier run has planned.
    again = plan_passage(planned.model_copy(update={"topic": second.upper()}), llm=_fake())
    assert again.topic == second

    llm = _fake()
    with pytest.raises(ValueError, match="no topic 'Canals' for academic section 2"):
        plan_passage(_state("academic", 2).model_copy(update={"topic": "Canals"}), llm=llm)
    assert llm.calls == []


def test_a_plan_outside_the_seed_list_falls_back_to_a_random_topic() -> None:
    old = PassagePlan(
        exam_type="academic", topic="Canals", genre="x", blueprint_slice=[], word_target=(1, 2)
    )
    state = _state().model_copy(update={"topic": "Canals", "plan": old})
    planned = plan_passage(state, llm=_fake(), rng=random.Random(7))
    assert planned.topic in _section_topics("academic", 1)


def test_graph_runs_the_planner_and_a_second_run_starts_clean(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delitem(NODE_REGISTRY, "generate_questions")
    monkeypatch.delitem(NODE_REGISTRY, "validate_solver")
    passage = PassageDraft(
        texts=[
            PassageText(heading=None, paragraphs=[Paragraph(label="A", text="river " * 700)]),
        ]
    )
    llm = _fake(PassageDraft=passage)
    graph = build_reading_graph(llm=llm, checkpointer=InMemorySaver())
    config: RunnableConfig = {"configurable": {"thread_id": "plan-1"}}
    first = ReadingGenerationState.model_validate(graph.invoke(_state(), config))

    assert [call.schema_name for call in llm.calls] == ["FactSheet", "PassageDraft"]
    assert {call.model for call in llm.calls} == {load_llm_settings().model_generator}
    assert first.status == "validated"
    assert first.plan is not None and first.passage is not None
    assert first.plan.word_target == (700, 950)
    assert first.topic in llm.calls[1].user  # the writer got the planned topic

    failed = first.model_copy(
        update={
            "status": "needs_human",
            "retry_count": 2,
            "validation": SolverValidation(passed=False, feedback=["old"]),
        }
    )
    config = {"configurable": {"thread_id": "plan-2"}}
    second = ReadingGenerationState.model_validate(graph.invoke(failed, config))
    assert second.topic != first.topic
    assert (second.status, second.retry_count, second.validation) == ("validated", 0, None)


def test_a_fake_client_without_answers_passes_through_only_on_a_fresh_state() -> None:
    """`listening-gen reading section --fake` (R-14) runs the real registry with no answers."""
    state = _state()
    assert plan_passage(state, llm=FakeLLMClient()) is state
    result = build_reading_graph(llm=FakeLLMClient()).invoke(state)
    assert result["status"] == "validated"
    with pytest.raises(FakeLLMMissingResponseError):
        plan_passage(plan_passage(state, llm=_fake()), llm=FakeLLMClient())


def test_bad_fact_sheets_are_rejected() -> None:
    with pytest.raises(ValidationError, match=r"claims\n.*at least 14 items .* not 13"):
        plan_passage(_state(), llm=_fake(FactSheet=_fact_sheet(claim_count=13)))

    bad_kind = _fact_sheet()
    bad_kind["claims"][0]["kind"] = "unsupported"
    with pytest.raises(ValidationError, match="kind"):
        plan_passage(_state(), llm=_fake(FactSheet=bad_kind))

    blank = {**_fact_sheet(), "forbidden_terms": ["Northmere", "Protocol Z", " "]}
    with pytest.raises(ValueError, match="blank"):
        plan_passage(_state(), llm=_fake(FactSheet=blank))
