"""LangGraph orchestration for one generated Listening section (MASTER_CONTEXT §9)."""

import logging
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from decimal import Decimal
from itertools import pairwise
from typing import TYPE_CHECKING, Any, Literal, Protocol
from uuid import UUID, uuid4

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from models import Script
from pydantic import BaseModel, Field
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from listening_core.db.models import GenerationRun
from listening_core.llm.client import LLMUsage, StructuredLLM
from listening_core.schemas.transcript import Transcript

if TYPE_CHECKING:
    from check_script import check_script, generate_script_with_retry
    from extract_keys_evidence import KeyedGroup, extract_keys_evidence
    from generate_questions import DraftGroup, generate_questions
    from plan_section import plan_section, target_duration_s
    from save_to_bank import save_to_bank
    from store_transcript import store_transcript
    from synthesize_audio import SynthesizedAudio, synthesize_audio
    from transcribe_align import transcribe_align
    from validate_solver import SectionValidation, solver_model, validate_solver
    from verify_evidence import verify_evidence
    from write_script import write_script
else:
    from nodes.check_script import check_script, generate_script_with_retry
    from nodes.extract_keys_evidence import KeyedGroup, extract_keys_evidence
    from nodes.generate_questions import DraftGroup, generate_questions
    from nodes.plan_section import plan_section, target_duration_s
    from nodes.save_to_bank import save_to_bank
    from nodes.store_transcript import store_transcript
    from nodes.synthesize_audio import SynthesizedAudio, synthesize_audio
    from nodes.transcribe_align import transcribe_align
    from nodes.validate_solver import SectionValidation, solver_model, validate_solver
    from nodes.verify_evidence import verify_evidence
    from nodes.write_script import write_script

logger = logging.getLogger(__name__)
MAX_RETRIES = 2

# Nodes whose real implementation is not merged yet. A real run would pay for an LLM script
# and then fail at the first of these, so the CLI refuses to start while any are listed.
UNAVAILABLE_NODES: tuple[str, ...] = ()

NODE_NAMES = (
    "plan_section",
    "write_script",
    "check_script",
    "synthesize_audio",
    "transcribe_align",
    "store_transcript",
    "generate_questions",
    "extract_keys_evidence",
    "verify_evidence",
    "validate_solver",
    "save_to_bank",
    "needs_human",
)


class GenerationState(BaseModel):
    """Checkpointable state, matching MASTER_CONTEXT §9."""

    section_no: int = Field(ge=1, le=4)
    topic: str = ""
    accent_profile: str = ""
    blueprint_slice: list[dict[str, object]] = Field(default_factory=list)
    script: Script | None = None
    audio_id: UUID | None = None
    audio: SynthesizedAudio | None = None  # TTS duration and per-turn timings
    transcript: Transcript | None = None
    needs_transcript_review: bool = False  # an ASR transcript of a real recording (L-09)
    groups: list[DraftGroup | KeyedGroup] = Field(default_factory=list)
    validation: SectionValidation | None = None
    retry_count: int = Field(default=0, ge=0, le=MAX_RETRIES)
    status: Literal["running", "validated", "needs_human", "failed"] = "running"
    cost_usd: Decimal = Decimal("0")


class UsageTrackingLLM(StructuredLLM, Protocol):
    usage_log: list[LLMUsage]


class CheckpointedGraph(Protocol):
    def invoke(self, input: Any, config: RunnableConfig | None = None) -> Any: ...

    def get_state(self, config: RunnableConfig) -> Any: ...


NodeHandler = Callable[[GenerationState], GenerationState]
# A node that also needs the run's LangGraph config (save_to_bank needs the run ID).
RunNode = Callable[[GenerationState, RunnableConfig | None], GenerationState]
SessionFactory = Callable[[], Session]


class RunLockedError(RuntimeError):
    """Another process holds the lease on this generation run."""


class _KeyedState(BaseModel):
    transcript: Transcript | None
    groups: list[KeyedGroup]
    validation: SectionValidation | None = None


def _state(value: object) -> GenerationState:
    if isinstance(value, GenerationState):
        return value
    if isinstance(value, Mapping):
        return GenerationState.model_validate(value)
    raise TypeError("LangGraph state must be a GenerationState or mapping")


def _require_llm(
    llm: UsageTrackingLLM | None, model: str, node_name: str
) -> tuple[UsageTrackingLLM, str]:
    if llm is None:
        raise RuntimeError(f"{node_name} requires an LLM client")
    if not model:
        raise ValueError(f"{node_name} requires a configured LLM model")
    return llm, model


def _write_script_node(
    state: GenerationState,
    *,
    llm: UsageTrackingLLM | None,
    model: str,
) -> GenerationState:
    client, selected_model = _require_llm(llm, model, "write_script")
    duration_s = target_duration_s(state.section_no)

    def generate(feedback: str) -> Script:
        script, _ = write_script(
            client,
            section_no=state.section_no,
            topic=state.topic,
            accent_profile=state.accent_profile,
            target_duration_s=duration_s,
            question_plan=state.blueprint_slice,
            model=selected_model,
            retry_feedback=feedback,
        )
        return script

    script, _ = generate_script_with_retry(
        generate, section_no=state.section_no, target_duration_s=duration_s
    )
    return state.model_copy(update={"script": script})


def _check_script_node(state: GenerationState) -> GenerationState:
    """Send a script that fails the checks to needs_human instead of raising.

    Raising would leave the bad script in the checkpoint, so every resume would fail the
    same way. ``write_script`` has already rewritten it as often as it may.
    """
    if state.script is None:
        raise ValueError("check_script needs state.script")
    report = check_script(
        state.script,
        section_no=state.section_no,
        target_duration_s=target_duration_s(state.section_no),
    )
    if report.passed:
        return state
    logger.warning("pipeline node=check_script failed: %s", "; ".join(report.errors))
    return state.model_copy(update={"status": "needs_human"})


def _synthesize_audio_node(
    state: GenerationState, *, session_factory: SessionFactory | None
) -> GenerationState:
    if session_factory is None:
        raise RuntimeError("synthesize_audio requires a database session factory")
    return synthesize_audio(state, session_factory=session_factory)


def _store_transcript_node(
    state: GenerationState, *, session_factory: SessionFactory | None
) -> GenerationState:
    if session_factory is None:
        raise RuntimeError("store_transcript requires a database session factory")
    return store_transcript(state, session_factory=session_factory)


def _generate_questions_node(
    state: GenerationState,
    *,
    llm: UsageTrackingLLM | None,
    model: str,
) -> GenerationState:
    client, selected_model = _require_llm(llm, model, "generate_questions")
    feedback = state.validation.feedback if state.validation else None
    input_state = state.model_copy(update={"validation": feedback})
    # On a retry, groups that passed stay as they are. The validator checks every group again.
    last = {keyed.group.id: keyed for keyed in state.groups if isinstance(keyed, KeyedGroup)}
    generated = generate_questions(
        input_state,
        llm=client,
        model=selected_model,
        last_attempt=[keyed.group for keyed in last.values()],
    )
    groups = [
        group if isinstance(group, KeyedGroup) else last.get(group.id, group)
        for group in generated.groups
    ]
    return generated.model_copy(update={"groups": groups, "validation": state.validation})


def _extract_keys_node(
    state: GenerationState,
    *,
    llm: UsageTrackingLLM | None,
    model: str,
) -> GenerationState:
    client, selected_model = _require_llm(llm, model, "extract_keys_evidence")
    drafts = [group for group in state.groups if not isinstance(group, KeyedGroup)]
    extracted = extract_keys_evidence(
        state.model_copy(update={"groups": drafts}), llm=client, model=selected_model
    )
    keyed = iter(extracted.groups)
    groups = [g if isinstance(g, KeyedGroup) else next(keyed) for g in state.groups]
    return state.model_copy(update={"groups": groups})


def _verify_evidence_node(state: GenerationState) -> GenerationState:
    if state.transcript is None:
        raise ValueError("verify_evidence needs state.transcript")
    groups = [_keyed_group(group) for group in state.groups]
    keyed_state = _KeyedState(transcript=state.transcript, groups=groups)
    verified = verify_evidence(keyed_state)
    return state.model_copy(update={"groups": verified.groups})


def _keyed_group(group: DraftGroup | KeyedGroup) -> KeyedGroup:
    if not isinstance(group, KeyedGroup):
        raise TypeError("This pipeline step requires keyed question groups")
    return group


def _validate_solver_node(
    state: GenerationState,
    *,
    llm: UsageTrackingLLM | None,
    model: str,
) -> GenerationState:
    client, selected_model = _require_llm(llm, model, "validate_solver")
    if state.transcript is None:
        raise ValueError("validate_solver needs state.transcript")
    keyed_state = _KeyedState(
        transcript=state.transcript,
        groups=[_keyed_group(group) for group in state.groups],
        validation=state.validation,
    )
    validated = validate_solver(keyed_state, llm=client, model=selected_model)
    return state.model_copy(update={"groups": validated.groups, "validation": validated.validation})


def _save_to_bank_node(
    state: GenerationState,
    config: RunnableConfig | None,
    *,
    session_factory: SessionFactory | None,
) -> GenerationState:
    if session_factory is None:
        raise RuntimeError("save_to_bank requires a database session factory")
    return save_to_bank(state, session_factory=session_factory, run_id=_run_id(config))


def _needs_human_node(state: GenerationState) -> GenerationState:
    return state.model_copy(update={"status": "needs_human"})


def _ignore_config(node: NodeHandler) -> RunNode:
    return lambda state, _config: node(state)


def _default_nodes(
    *,
    llm: UsageTrackingLLM | None,
    generator_model: str,
    validator_model: str,
    session_factory: SessionFactory | None,
) -> dict[str, NodeHandler]:
    return {
        "plan_section": lambda state: plan_section(state),
        "write_script": lambda state: _write_script_node(state, llm=llm, model=generator_model),
        "check_script": _check_script_node,
        "synthesize_audio": lambda state: _synthesize_audio_node(
            state, session_factory=session_factory
        ),
        "transcribe_align": transcribe_align,
        "store_transcript": lambda state: _store_transcript_node(
            state, session_factory=session_factory
        ),
        "generate_questions": lambda state: _generate_questions_node(
            state, llm=llm, model=generator_model
        ),
        "extract_keys_evidence": lambda state: _extract_keys_node(
            state, llm=llm, model=generator_model
        ),
        "verify_evidence": _verify_evidence_node,
        "validate_solver": lambda state: _validate_solver_node(
            state, llm=llm, model=validator_model
        ),
        "needs_human": _needs_human_node,
    }


def _retry_route(node: RunNode) -> RunNode:
    def validate(state: GenerationState, config: RunnableConfig | None) -> GenerationState:
        updated = node(state, config)
        if updated.validation is None:
            raise ValueError("validate_solver must set state.validation")
        if updated.validation.passed:
            return updated
        if updated.retry_count < MAX_RETRIES:
            return updated.model_copy(update={"retry_count": updated.retry_count + 1})
        return updated.model_copy(update={"status": "needs_human"})

    return validate


def _script_route(state: GenerationState | Mapping[str, object]) -> str:
    return "needs_human" if _state(state).status == "needs_human" else "synthesize_audio"


def _validation_route(state: GenerationState | Mapping[str, object]) -> str:
    current = _state(state)
    if current.validation is None:
        raise ValueError("validate_solver must set state.validation")
    if current.validation.passed:
        return "save_to_bank"
    if current.status == "needs_human":
        return "needs_human"
    return "generate_questions"


def _run_id(config: RunnableConfig | None) -> UUID:
    configurable = config.get("configurable", {}) if config else {}
    if not isinstance(configurable, Mapping):
        raise ValueError("LangGraph run config must contain configurable.thread_id")
    thread_id = configurable.get("thread_id")
    try:
        return UUID(str(thread_id))
    except (ValueError, TypeError) as exc:
        raise ValueError("LangGraph thread_id must be the generation run UUID") from exc


def _save_progress(
    session_factory: SessionFactory | None,
    config: RunnableConfig | None,
    state: GenerationState,
    cost_delta: Decimal,
) -> None:
    """Mirror the state into generation_runs and add this node's cost to the running total.

    The column is a running total, not a copy of ``state.cost_usd``: a node that failed was
    paid for, but its cost never reaches the checkpoint the run resumes from.
    """
    if session_factory is None:
        return
    run_id = _run_id(config)
    with session_factory() as session, session.begin():
        run = session.get(GenerationRun, run_id)
        if run is None:
            raise LookupError(f"generation run {run_id} does not exist")
        run.state = state.model_dump(mode="json")
        run.status = state.status
        run.retries = state.retry_count
        if cost_delta:
            run.cost_usd = GenerationRun.cost_usd + cost_delta


def _usage_delta(llm: UsageTrackingLLM | None, start: int) -> tuple[int, int, Decimal, bool]:
    if llm is None:
        return 0, 0, Decimal("0"), True
    usage = llm.usage_log[start:]
    input_tokens = sum(item.input_tokens for item in usage)
    output_tokens = sum(item.output_tokens for item in usage)
    cost = sum(
        (Decimal(str(item.cost_usd)) for item in usage if item.cost_usd is not None),
        start=Decimal("0"),
    )
    return input_tokens, output_tokens, cost, all(item.cost_usd is not None for item in usage)


def _instrument(
    name: str,
    node: RunNode,
    *,
    llm: UsageTrackingLLM | None,
    session_factory: SessionFactory | None,
) -> Callable[..., dict[str, object]]:
    def invoke(raw_state: object, config: RunnableConfig | None = None) -> dict[str, object]:
        state = _state(raw_state)
        started = time.perf_counter()
        usage_start = len(llm.usage_log) if llm is not None else 0
        try:
            updated = node(state, config)
        except Exception:
            elapsed = time.perf_counter() - started
            input_tokens, output_tokens, cost, known = _usage_delta(llm, usage_start)
            failed = state.model_copy(
                update={"status": "failed", "cost_usd": state.cost_usd + cost}
            )
            logger.info(
                "pipeline node=%s duration_s=%.3f input_tokens=%d output_tokens=%d "
                "token_cost_usd=%s status=failed",
                name,
                elapsed,
                input_tokens,
                output_tokens,
                f"{cost:.6f}" if known else "unknown",
            )
            _save_progress(session_factory, config, failed, cost)
            raise

        elapsed = time.perf_counter() - started
        input_tokens, output_tokens, cost, known = _usage_delta(llm, usage_start)
        updated = updated.model_copy(update={"cost_usd": updated.cost_usd + cost})
        logger.info(
            "pipeline node=%s duration_s=%.3f input_tokens=%d output_tokens=%d "
            "token_cost_usd=%s status=%s",
            name,
            elapsed,
            input_tokens,
            output_tokens,
            f"{cost:.6f}" if known else "unknown",
            updated.status,
        )
        _save_progress(session_factory, config, updated, cost)
        return updated.model_dump(mode="json")

    return invoke


def build_generation_graph(
    *,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    llm: UsageTrackingLLM | None = None,
    generator_model: str = "",
    validator_model: str = "",
    session_factory: SessionFactory | None = None,
    node_overrides: Mapping[str, NodeHandler] | None = None,
    interrupt_before: Sequence[str] | None = None,
) -> CheckpointedGraph:
    """Create the documented graph, with injectable nodes for isolated tests."""
    plain = _default_nodes(
        llm=llm,
        generator_model=generator_model,
        validator_model=validator_model,
        session_factory=session_factory,
    )
    overrides = dict(node_overrides or {})
    unknown = set(overrides) - set(NODE_NAMES)
    if unknown:
        raise ValueError(f"unknown generation nodes: {', '.join(sorted(unknown))}")
    plain.update(overrides)
    nodes = {name: _ignore_config(node) for name, node in plain.items()}
    if "save_to_bank" not in overrides:
        nodes["save_to_bank"] = lambda state, config: _save_to_bank_node(
            state, config, session_factory=session_factory
        )
    nodes["validate_solver"] = _retry_route(nodes["validate_solver"])

    builder = StateGraph(GenerationState)
    for name in NODE_NAMES:
        builder.add_node(
            name,
            _instrument(name, nodes[name], llm=llm, session_factory=session_factory),
        )

    builder.add_edge(START, "plan_section")
    builder.add_edge("plan_section", "write_script")
    builder.add_edge("write_script", "check_script")
    builder.add_conditional_edges(
        "check_script",
        _script_route,
        {"synthesize_audio": "synthesize_audio", "needs_human": "needs_human"},
    )
    for start, end in pairwise(NODE_NAMES[3:10]):
        builder.add_edge(start, end)
    builder.add_conditional_edges(
        "validate_solver",
        _validation_route,
        {
            "generate_questions": "generate_questions",
            "save_to_bank": "save_to_bank",
            "needs_human": "needs_human",
        },
    )
    builder.add_edge("save_to_bank", END)
    builder.add_edge("needs_human", END)
    return builder.compile(
        checkpointer=checkpointer,
        interrupt_before=list(interrupt_before) if interrupt_before else None,
    )


def _lock_key(run_id: UUID) -> int:
    return int.from_bytes(run_id.bytes[:8], "big", signed=True)


@contextmanager
def run_lock(engine: Engine, run_id: UUID) -> Iterator[None]:
    """Hold a PostgreSQL advisory lock on the run for as long as one process works on it.

    The lock lives on a dedicated connection, so it ends with the process even after a
    crash. That is what lets ``resume`` accept a ``running`` run whose process died, while
    refusing one that another process is still working on.
    """
    key = _lock_key(run_id)
    with engine.connect() as connection:
        locked = connection.scalar(select(func.pg_try_advisory_lock(key)))
        connection.commit()
        if not locked:
            raise RunLockedError(f"generation run {run_id} is in use by another process")
        try:
            yield
        finally:
            connection.execute(select(func.pg_advisory_unlock(key)))
            connection.commit()


def create_generation_run(
    state: GenerationState, session_factory: SessionFactory, *, run_id: UUID | None = None
) -> UUID:
    """Insert the single generation_runs row that checkpoints will update."""
    if not state.topic.strip() or not state.blueprint_slice:
        raise ValueError("generation state must be planned before creating a run")
    run_id = run_id or uuid4()
    with session_factory() as session, session.begin():
        session.add(
            GenerationRun(
                id=run_id,
                section_no=state.section_no,
                topic=state.topic,
                state=state.model_dump(mode="json"),
                status="running",
                retries=0,
                cost_usd=Decimal("0"),
            )
        )
    return run_id


def run_generation(
    graph: CheckpointedGraph,
    state: GenerationState,
    session_factory: SessionFactory,
    *,
    engine: Engine,
    on_start: Callable[[UUID], None] | None = None,
) -> tuple[UUID, GenerationState]:
    """Create a run record, then invoke the graph using its UUID as checkpoint thread ID.

    ``on_start`` receives the run ID before the first node runs, so a caller can show it
    even if the run later fails and needs ``resume``.
    """
    planned = plan_section(state)
    run_id = uuid4()
    with run_lock(engine, run_id):
        create_generation_run(planned, session_factory, run_id=run_id)
        if on_start is not None:
            on_start(run_id)
        result = graph.invoke(
            planned.model_dump(mode="json"),
            config={"configurable": {"thread_id": str(run_id)}},
        )
    return run_id, _state(result)


def resume_generation(
    graph: CheckpointedGraph,
    run_id: UUID,
    session_factory: SessionFactory,
    *,
    engine: Engine,
) -> GenerationState:
    """Resume the saved graph thread from its last PostgreSQL checkpoint.

    Raises ``RunLockedError`` while another process is working on the run.
    """
    with run_lock(engine, run_id):
        with session_factory() as session, session.begin():
            run = session.get(GenerationRun, run_id)
            if run is None:
                raise LookupError(f"generation run {run_id} does not exist")
            if run.status not in {"running", "failed"}:
                raise ValueError(
                    f"generation run {run_id} is not resumable from status {run.status}"
                )
            initial_state = run.state
            if not isinstance(initial_state, Mapping):
                raise TypeError(f"generation run {run_id} has invalid saved state")
            initial_state = dict(initial_state)
            run.status = "running"

        config: RunnableConfig = {"configurable": {"thread_id": str(run_id)}}
        snapshot = graph.get_state(config)
        if isinstance(getattr(snapshot, "values", None), Mapping) and snapshot.values:
            result = graph.invoke(None, config=config)
        else:
            result = graph.invoke(initial_state, config=config)
    return _state(result)


__all__ = [
    "UNAVAILABLE_NODES",
    "GenerationState",
    "RunLockedError",
    "build_generation_graph",
    "create_generation_run",
    "resume_generation",
    "run_generation",
    "run_lock",
    "solver_model",
]
