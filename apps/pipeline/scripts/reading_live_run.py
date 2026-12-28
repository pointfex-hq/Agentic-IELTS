"""llm-live: manually generate one Reading section. Never run from CI."""

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

# The pipeline uses top-level imports. Support direct execution from the source checkout.
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from graphs.reading_generation import STEPS, build_reading_graph
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from reading_models import ReadingGenerationState

from listening_core.config import daily_budget_usd, load_llm_settings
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


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="llm-live: generate one Reading section with the configured paid provider.",
        epilog="Requires LLM_API_KEY, LLM_DAILY_BUDGET_USD and a migrated DATABASE_URL. "
        "Budget accounting applies even without --save.",
    )
    parser.add_argument(
        "--exam-type",
        required=True,
        choices=("academic", "general"),
        help="Academic or General Training",
    )
    parser.add_argument(
        "--section", required=True, type=int, choices=(1, 2, 3), help="Reading section number"
    )
    parser.add_argument(
        "--save",
        action="store_true",
        help="persist a validated section to the bank (default: preview only)",
    )
    args = parser.parse_args(argv)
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
    # TODO(R-23): replace when merged. Never silently pass through an absent bank node.
    missing = [name for name in STEPS if name not in NODE_REGISTRY]
    if args.save and "save_to_bank" not in NODE_REGISTRY:
        missing.append("save_to_bank")
    if missing:
        parser.error("incomplete Reading registry: " + ", ".join(missing))
    for name in ("DATABASE_URL", "LLM_PROVIDER", "LLM_MODEL_GENERATOR", "LLM_MODEL_VALIDATOR"):
        if not os.getenv(name, "").strip():
            parser.error(f"{name} is required")

    client = create_llm_client(load_llm_settings(), offline=True)
    config: RunnableConfig = {"configurable": {"thread_id": f"reading:{uuid4()}"}}
    graph = build_reading_graph(
        llm=client, checkpointer=InMemorySaver(), interrupt_before=["save_to_bank"]
    )
    initial = ReadingGenerationState(exam_type=args.exam_type, section_no=args.section)
    try:
        state = ReadingGenerationState.model_validate(graph.invoke(initial, config))
        _report(state)
        if state.status == "needs_human":
            print("status: needs_human")
            return 1
        if (
            not state.validation
            or not state.validation.passed
            or graph.get_state(config).next != ("save_to_bank",)
        ):
            print("Section did not pass validation. Nothing saved.", file=sys.stderr)
            return 1
        if args.save:
            saved = ReadingGenerationState.model_validate(graph.invoke(None, config))
            print("status:", saved.status)
            return 0 if saved.status == "validated" else 1
        print("status: preview (nothing saved)")
        return 0
    except (PassageCheckError, QuestionGenerationError) as exc:
        _report(ReadingGenerationState.model_validate(graph.get_state(config).values))
        for error in exc.errors:
            print("violation:", error, file=sys.stderr)
        return 1
    except BudgetExceededError:
        print("Daily budget exhausted or model pricing unavailable.", file=sys.stderr)
        return 1
    finally:
        unknown = any(u.cost_usd is None for u in client.usage_log)
        print("cost_usd:", "unknown" if unknown else f"{client.total_cost_usd:.6f}")


if __name__ == "__main__":
    raise SystemExit(main())
