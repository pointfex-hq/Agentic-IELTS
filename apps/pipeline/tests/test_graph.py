from typing import TYPE_CHECKING
from uuid import UUID

import pytest
from assemble import (
    AssemblyGroup,
    AssemblyQuestion,
    AssemblySection,
    assign_question_numbers,
)
from graphs.generation import (
    NODE_NAMES,
    GenerationState,
    NodeHandler,
    build_generation_graph,
)
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver

if TYPE_CHECKING:
    from validate_solver import SectionValidation, ValidationMetrics
else:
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


def _sections(count: int = 4) -> list[AssemblySection]:
    sections = []
    for section_no in reversed(range(1, count + 1)):
        base = (section_no - 1) * 10
        questions = tuple(
            AssemblyQuestion(
                id=UUID(int=base + number + 1),
                number=base + number + 1,
                status="validated",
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
