"""Checkpointable Reading section generation (§R8)."""

from collections.abc import Callable
from inspect import signature
from itertools import pairwise
from typing import TYPE_CHECKING, Any

from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from graphs.generation import CheckpointedGraph

if TYPE_CHECKING:
    from reading import NODE_REGISTRY
else:
    from nodes.reading import NODE_REGISTRY
from reading_models import MAX_RETRIES, ReadingGenerationState

from listening_core.llm.client import StructuredLLM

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


def build_reading_graph(
    *,
    llm: StructuredLLM,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    interrupt_before: list[str] | None = None,
) -> CheckpointedGraph:
    """Bind the client outside checkpointed state and resolve each node at build time."""

    def bind(name: str) -> Callable[[ReadingGenerationState], ReadingGenerationState]:
        node = NODE_REGISTRY.get(name, _stub)
        uses_llm = "llm" in signature(node).parameters

        def run(state: ReadingGenerationState) -> ReadingGenerationState:
            updated = node(state, llm=llm) if uses_llm else node(state)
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
