from typing import TYPE_CHECKING

import cli
import pytest
from graphs.reading_generation import build_reading_graph
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import ValidationError

if TYPE_CHECKING:
    from reading import NODE_REGISTRY
else:
    from nodes.reading import NODE_REGISTRY
from reading_models import Claim, FactSheet, ReadingGenerationState, SolverValidation

from listening_core.llm.fake import FakeLLMClient


@pytest.fixture(autouse=True)
def empty_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(NODE_REGISTRY):
        monkeypatch.delitem(NODE_REGISTRY, name)


def test_stub_resume() -> None:
    graph = build_reading_graph(
        llm=FakeLLMClient(), checkpointer=InMemorySaver(), interrupt_before=["generate_questions"]
    )

    config: RunnableConfig = {"configurable": {"thread_id": "reading:test"}}
    graph.invoke(ReadingGenerationState(exam_type="general", section_no=2), config)
    assert graph.get_state(config).next == ("generate_questions",)
    result = ReadingGenerationState.model_validate(graph.invoke(None, config))
    assert (result.module, result.exam_type, result.section_no) == ("reading", "general", 2)
    assert result.status == "validated"


@pytest.mark.parametrize("failures", [0, 1, 2, 3])
def test_retry(monkeypatch: pytest.MonkeyPatch, failures: int) -> None:
    attempts: list[int] = []
    saved: list[int] = []

    def generate(state: ReadingGenerationState) -> ReadingGenerationState:
        if attempts:
            assert state.validation and state.validation.feedback == ["retry"]
        attempts.append(state.retry_count)
        return state

    def validate(state: ReadingGenerationState) -> ReadingGenerationState:
        state.validation = SolverValidation(passed=len(attempts) > failures, feedback=["retry"])
        return state

    def save(state: ReadingGenerationState) -> ReadingGenerationState:
        saved.append(state.retry_count)
        return state

    monkeypatch.setitem(NODE_REGISTRY, "generate_questions", generate)
    monkeypatch.setitem(NODE_REGISTRY, "validate_solver", validate)
    monkeypatch.setitem(NODE_REGISTRY, "save_to_bank", save)
    graph = build_reading_graph(llm=FakeLLMClient())
    result = graph.invoke(ReadingGenerationState(exam_type="academic", section_no=1))
    assert attempts == list(range(min(failures, 2) + 1))
    assert saved == ([] if failures == 3 else [failures])
    assert result["status"] == ("needs_human" if failures == 3 else "validated")


def test_reading_cli(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(SystemExit) as help_exit:
        cli.main(["reading", "--help"])
    assert help_exit.value.code == 0
    help_text = capsys.readouterr().out
    assert all(name in help_text for name in ("section", "resume", "status"))
    args = ["reading", "section", "--fake", "--exam-type", "general", "--section"]
    assert cli.main([*args, "3"]) == 0
    assert "validated" in capsys.readouterr().out
    with pytest.raises(SystemExit) as invalid:
        cli.main([*args, "4"])
    assert invalid.value.code == 2


def test_registered_order_and_client(monkeypatch: pytest.MonkeyPatch) -> None:
    client = FakeLLMClient()
    visited: list[str] = []
    expected = [
        "plan_passage",
        "write_passage",
        "check_passage",
        "generate_questions",
        "extract_keys_evidence",
        "verify_evidence",
        "validate_solver",
        "save_to_bank",
    ]

    for name in expected:

        def record(
            state: ReadingGenerationState, *, llm: FakeLLMClient, step: str = name
        ) -> ReadingGenerationState:
            assert llm is client
            visited.append(step)
            if step == "validate_solver":
                state.validation = SolverValidation(passed=True)
            return state

        monkeypatch.setitem(NODE_REGISTRY, name, record)
    build_reading_graph(llm=client).invoke(
        ReadingGenerationState(exam_type="general", section_no=3)
    )
    assert visited == expected


def test_fact_sheet_bounds() -> None:
    claims = [Claim(id=str(i), text=f"Detail {i}", kind="detail") for i in range(14)]
    sheet = FactSheet(
        claims=claims, planned_absent=["a", "b", "c", "d"], forbidden_terms=["e", "f", "g"]
    )
    for key, invalid in [
        ("claims", claims[:-1]),
        ("planned_absent", ["a"] * 7),
        ("forbidden_terms", ["a"] * 2),
    ]:
        with pytest.raises(ValidationError):
            FactSheet.model_validate({**sheet.model_dump(), key: invalid})
