"""llm-live: manually generate one Reading section. Never run from CI."""

import argparse
import os
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

# The pipeline uses top-level imports. Support direct execution from the source checkout.
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from graphs.generation import RunLockedError, SessionFactory, run_lock
from graphs.reading_generation import STEPS, build_reading_graph
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from reading_models import ReadingGenerationState
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from listening_core.config import daily_budget_usd, load_llm_settings
from listening_core.db.models import GenerationRun, Section
from listening_core.db.session import database_engine
from listening_core.llm.budget import BudgetExceededError
from listening_core.llm.client import create_llm_client
from listening_core.schemas.reading import Passage

if TYPE_CHECKING:
    from generate_questions import QuestionGenerationError
    from reading import NODE_REGISTRY
    from reading.check_passage import PassageCheckError
else:
    from nodes.generate_questions import QuestionGenerationError
    from nodes.reading import NODE_REGISTRY
    from nodes.reading.check_passage import PassageCheckError


def _report(state: ReadingGenerationState) -> None:
    print("plan:", state.plan.model_dump_json() if state.plan else "unavailable")
    passage = state.passage
    print("word_count:", passage.word_count if isinstance(passage, Passage) else "unavailable")
    validation = state.validation
    print("solver:", ("pass" if validation.passed else "fail") if validation else "not run")
    print("retries:", state.retry_count)
    for group in state.groups:
        for entry in getattr(group, "validation", {}).values():
            if entry.get("error"):
                print("violation:", entry.get("message", entry["error"]))
    if validation:
        for line in validation.feedback:
            print("feedback:", line)


@contextmanager
def _bank(run_id: UUID) -> Iterator[tuple[BaseCheckpointSaver[Any], SessionFactory]]:
    """Checkpoints in PostgreSQL, so that a paid step survives any later failure."""
    engine = database_engine()
    dsn = engine.url.set(drivername="postgresql").render_as_string(hide_password=False)
    try:
        with run_lock(engine, run_id), PostgresSaver.from_conn_string(dsn) as saver:
            saver.setup()
            yield saver, sessionmaker(engine, expire_on_commit=False)
    finally:
        engine.dispose()


def _create_run(sessions: SessionFactory, run_id: UUID, state: ReadingGenerationState) -> None:
    """Insert the generation_runs row. An unusable bank fails here, before any paid call."""
    with sessions() as session, session.begin():
        session.add(
            GenerationRun(
                id=run_id,
                module="reading",
                section_no=state.section_no,
                topic=state.topic,
                state=state.model_dump(mode="json"),
                status="running",
                retries=0,
                cost_usd=Decimal(0),
            )
        )


def _record_run(
    sessions: SessionFactory, run_id: UUID, state: ReadingGenerationState, cost: float
) -> None:
    """Mirror the last checkpoint and add this invocation's cost, whatever the outcome."""
    with sessions() as session, session.begin():
        run = session.get_one(GenerationRun, run_id, with_for_update=True)
        run.cost_usd += Decimal(str(cost))
        if run.test_id is None:  # save_to_bank writes the rest when it saves the section
            run.topic = state.topic
            run.state = state.model_dump(mode="json", serialize_as_any=True)
            run.status = "needs_human" if state.status == "needs_human" else "failed"
            run.retries = state.retry_count
            return
        section_id = session.scalar(
            select(Section.id).where(
                Section.test_id == run.test_id, Section.section_no == run.section_no
            )
        )
        print(f"section_id={section_id} test_id={run.test_id}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="llm-live: generate one Reading section with the configured paid provider.",
        epilog="Requires LLM_API_KEY, LLM_DAILY_BUDGET_USD and a migrated DATABASE_URL. "
        "Budget accounting applies even without --save.",
    )
    parser.add_argument(
        "--exam-type",
        choices=("academic", "general"),
        help="Academic or General Training (required for a new run)",
    )
    parser.add_argument(
        "--section",
        type=int,
        choices=(1, 2, 3),
        help="Reading section number (required for a new run)",
    )
    parser.add_argument(
        "--save",
        action="store_true",
        help="persist a validated section to the bank (default: preview only)",
    )
    parser.add_argument(
        "--resume",
        type=UUID,
        metavar="RUN_ID",
        help="continue an interrupted --save run without paying again for its finished steps",
    )
    args = parser.parse_args(argv)
    if args.resume is None and (args.exam_type is None or args.section is None):
        parser.error("--exam-type and --section are required")
    if args.resume and (args.exam_type or args.section):
        parser.error("--resume continues a saved run: leave out --exam-type and --section")
    if os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"):
        parser.error("llm-live is disabled in CI")
    if not os.getenv("LLM_API_KEY", "").strip():
        parser.error("LLM_API_KEY is required")
    try:
        budget = daily_budget_usd()
    except ValueError as exc:
        parser.error(str(exc))
    if budget is None or budget <= 0:
        parser.error("set a positive LLM_DAILY_BUDGET_USD")
    # Never silently pass through an absent node.
    missing = [name for name in STEPS if name not in NODE_REGISTRY]
    save = args.save or args.resume is not None
    if save and "save_to_bank" not in NODE_REGISTRY:
        missing.append("save_to_bank")
    if missing:
        parser.error("incomplete Reading registry: " + ", ".join(missing))
    for name in ("DATABASE_URL", "LLM_PROVIDER", "LLM_MODEL_GENERATOR", "LLM_MODEL_VALIDATOR"):
        if not os.getenv(name, "").strip():
            parser.error(f"{name} is required")

    run_id = args.resume or uuid4()
    if not save:
        return _generate(args, run_id, InMemorySaver(), None)
    try:
        with _bank(run_id) as (saver, sessions):
            print(f"run_id={run_id}", flush=True)
            return _generate(args, run_id, saver, sessions)
    except RunLockedError as exc:
        print(exc, file=sys.stderr)
        return 1


def _generate(
    args: argparse.Namespace,
    run_id: UUID,
    checkpointer: BaseCheckpointSaver[Any],
    sessions: SessionFactory | None,
) -> int:
    client = create_llm_client(load_llm_settings(), offline=True)
    config: RunnableConfig = {"configurable": {"thread_id": f"reading:{run_id}"}}
    graph = build_reading_graph(
        llm=client,
        checkpointer=checkpointer,
        interrupt_before=["save_to_bank"],
        session_factory=sessions,
    )
    initial: ReadingGenerationState | None = None  # None continues from the last checkpoint
    if args.resume is None:
        initial = ReadingGenerationState(exam_type=args.exam_type, section_no=args.section)
        if sessions is not None:
            _create_run(sessions, run_id, initial)
    elif not graph.get_state(config).values:
        print(f"No checkpoint for run {run_id}. Nothing resumed.", file=sys.stderr)
        return 1
    try:
        if initial is not None or graph.get_state(config).next not in ((), ("save_to_bank",)):
            graph.invoke(initial, config)
        snapshot = graph.get_state(config)
        state = ReadingGenerationState.model_validate(snapshot.values)
        _report(state)
        if state.status == "needs_human":
            print("status: needs_human")
            return 1
        if (
            not state.validation
            or not state.validation.passed
            or snapshot.next not in ((), ("save_to_bank",))
        ):
            print("Section did not pass validation. Nothing saved.", file=sys.stderr)
            return 1
        if sessions is None:
            print("status: preview (nothing saved)")
            return 0
        if snapshot.next:
            state = ReadingGenerationState.model_validate(graph.invoke(None, config))
        print("status:", state.status)
        return 0 if state.status == "validated" else 1
    except (PassageCheckError, QuestionGenerationError) as exc:
        _report(ReadingGenerationState.model_validate(graph.get_state(config).values))
        for error in exc.errors:
            print("violation:", error, file=sys.stderr)
        if isinstance(exc, QuestionGenerationError):  # a stored passage stays wrong
            _resume_hint(run_id, sessions)
        return 1
    except BudgetExceededError:
        print("Daily budget exhausted or model pricing unavailable.", file=sys.stderr)
        _resume_hint(run_id, sessions)
        return 1
    except Exception:
        _resume_hint(run_id, sessions)
        raise
    finally:
        unknown = any(u.cost_usd is None for u in client.usage_log)
        print("cost_usd:", "unknown" if unknown else f"{client.total_cost_usd:.6f}")
        if sessions is not None:
            values = graph.get_state(config).values or initial
            last = ReadingGenerationState.model_validate(values)
            _record_run(sessions, run_id, last, client.total_cost_usd)


def _resume_hint(run_id: UUID, sessions: SessionFactory | None) -> None:
    if sessions is not None:
        print(f"Finished steps are kept. Continue with: --resume {run_id}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
