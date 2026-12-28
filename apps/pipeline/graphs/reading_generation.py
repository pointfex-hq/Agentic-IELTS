"""Checkpointable Reading section generation (§R8)."""

from collections.abc import Callable
from inspect import signature
from itertools import pairwise
from typing import TYPE_CHECKING, Any
from uuid import UUID

from langchain_core.runnables import RunnableConfig, RunnableLambda
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from graphs.generation import CheckpointedGraph, SessionFactory

if TYPE_CHECKING:
    from reading import NODE_REGISTRY
else:
    from nodes.reading import NODE_REGISTRY
from reading_models import MAX_RETRIES, ReadingGenerationState

from listening_core.llm.client import StructuredLLM
from listening_core.llm.fake import FakeLLMClient

STEPS = (
    "plan_passage",
    "write_passage",
    "check_passage",
    "generate_questions",
    "extract_keys_evidence",
    "verify_evidence",
    "validate_solver",
)


def _stub(state: ReadingGenerationState) -> ReadingGenerationState:
    return state


def _route(state: ReadingGenerationState) -> str:
    if state.status == "needs_human":
        return "needs_human"
    if state.validation and not state.validation.passed:
        return "generate_questions"
    return "save_to_bank"


def _run_id(config: RunnableConfig) -> UUID:
    thread_id = str(config.get("configurable", {}).get("thread_id"))
    try:
        return UUID(thread_id.removeprefix("reading:"))
    except ValueError as exc:
        raise ValueError("Reading thread_id must be reading:<generation run UUID>") from exc


def build_reading_graph(
    *,
    llm: StructuredLLM,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    interrupt_before: list[str] | None = None,
    session_factory: SessionFactory | None = None,
) -> CheckpointedGraph:
    """Bind the client outside checkpointed state and resolve each node at build time.

    ``session_factory`` is what ``save_to_bank`` writes with. The run ID is the UUID in the
    thread ID. Both are checked before the first LLM call, so that no paid section is refused
    at the last node. Only a fake run may go without a bank: it then saves nothing.
    """

    def bind(
        name: str,
    ) -> Callable[[ReadingGenerationState, RunnableConfig], ReadingGenerationState]:
        node = NODE_REGISTRY.get(name, _stub)
        if session_factory is None and "session_factory" in signature(node).parameters:
            if isinstance(llm, FakeLLMClient):
                node = _stub
            elif name not in (interrupt_before or []):
                raise ValueError(f"{name} needs session_factory: a paid run must be able to save")
        parameters = signature(node).parameters

        def run(state: ReadingGenerationState, config: RunnableConfig) -> ReadingGenerationState:
            available: dict[str, object] = {"llm": llm}
            if session_factory is not None:
                available |= {"session_factory": session_factory, "run_id": _run_id(config)}
            updated = node(state, **{k: v for k, v in available.items() if k in parameters})
            if name == "validate_solver":
                if node is not _stub and updated.validation is None:
                    raise ValueError("validate_solver must return validation")
                if updated.validation and not updated.validation.passed:
                    if updated.retry_count == MAX_RETRIES:
                        updated.status = "needs_human"
                    else:
                        updated.retry_count += 1
            elif name == "save_to_bank" and updated.status == "running":
                updated.status = "validated"
            elif name == "needs_human":
                updated.status = "needs_human"
            return updated

        return run

    builder = StateGraph(ReadingGenerationState)
    for name in (*STEPS, "save_to_bank", "needs_human"):
        builder.add_node(name, RunnableLambda(bind(name)))
    for source, target in pairwise((START, *STEPS)):
        builder.add_edge(source, target)
    builder.add_conditional_edges(
        "validate_solver", _route, ["generate_questions", "save_to_bank", "needs_human"]
    )
    builder.add_edge("save_to_bank", END)
    builder.add_edge("needs_human", END)
    return builder.compile(checkpointer=checkpointer, interrupt_before=interrupt_before)
