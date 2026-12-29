"""CLI entrypoint for the L-44 LLM evaluation harness.

Run deterministic CI mode:
    PYTHONPATH=apps/pipeline uv run python -m evals --fake --md-out docs/reports/llm-evals.md

Run live mode manually (requires LLM_PROVIDER, LLM_API_KEY, and model env vars):
    PYTHONPATH=apps/pipeline uv run python -m evals --live --md-out docs/reports/llm-evals.md

The Reading cases (R-25) run in fake mode only and are added after the Listening report. Each case
carries its expected result, so they need no baseline: any difference fails the run.
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from evals.baseline import (
    BaselineModeMismatchError,
    EvalMode,
    baseline_from_report,
    check_baseline_mode,
    compare_baseline,
    default_baseline_path,
    load_baseline,
    render_markdown_report,
    save_baseline,
)
from evals.explainer_eval import (
    DEFAULT_EXPLAINER_DATA,
    ReadingExplainerMetrics,
    evaluate_explainer,
    evaluate_reading_explainer,
    load_explainer_cases,
    load_reading_explainer_cases,
)
from evals.schemas import EvalBaseline, EvalReport
from evals.validator_eval import (
    DEFAULT_VALIDATOR_DATA,
    ReadingSolverMetrics,
    evaluate_reading_solver,
    evaluate_validator,
    load_reading_solver_cases,
    load_validator_cases,
)
from listening_core.config import load_llm_settings
from listening_core.llm.client import StructuredLLM, create_llm_client


class _AutoBaselineType:
    """Sentinel selecting the mode-specific default baseline file."""


_AUTO_BASELINE = _AutoBaselineType()


def run_eval(
    *,
    mode: EvalMode = "fake",
    validator_data: Path = DEFAULT_VALIDATOR_DATA,
    explainer_data: Path = DEFAULT_EXPLAINER_DATA,
    baseline_path: Path | _AutoBaselineType | None = _AUTO_BASELINE,
    threshold_override: float | None = None,
    llm_judge: bool = False,
    validator_llm: StructuredLLM | None = None,
    explainer_llm: StructuredLLM | None = None,
    judge_llm: StructuredLLM | None = None,
) -> tuple[EvalReport, EvalBaseline | None]:
    """Execute both validator and explainer evaluations and compare against ``baseline_path``.

    When ``baseline_path`` is omitted, uses the mode-specific baseline file
    (``baseline.fake.json`` for ``fake`` mode, ``baseline.live.json`` for ``live`` mode).
    Raises :class:`BaselineModeMismatchError` before running any LLM calls if an existing
    baseline file has a different ``mode`` than ``mode``.
    """
    resolved_baseline_path = (
        default_baseline_path(mode)
        if isinstance(baseline_path, _AutoBaselineType)
        else baseline_path
    )
    baseline: EvalBaseline | None = None
    if resolved_baseline_path is not None and resolved_baseline_path.exists():
        baseline = load_baseline(resolved_baseline_path)
        check_baseline_mode(baseline, mode)

    v_cases = load_validator_cases(validator_data)
    e_cases = load_explainer_cases(explainer_data)

    v_model = "fake-validator" if mode == "fake" else "live-validator"
    e_model = "fake-explainer" if mode == "fake" else "live-explainer"
    j_model = "fake-judge" if mode == "fake" else "live-judge"

    if mode == "live":
        needs_live_client = (
            validator_llm is None or explainer_llm is None or (llm_judge and judge_llm is None)
        )
        if needs_live_client:
            settings = load_llm_settings()
            live_client: StructuredLLM = create_llm_client(settings)
            v_model = settings.model_validator or settings.model_generator
            e_model = settings.model_explainer or settings.model_generator
            j_model = settings.model_validator or e_model
            if not v_model or not e_model:
                raise ValueError(
                    "Live mode requires LLM_MODEL_VALIDATOR and LLM_MODEL_EXPLAINER "
                    "(or LLM_MODEL_GENERATOR)"
                )
            validator_llm = validator_llm or live_client
            explainer_llm = explainer_llm or live_client
            if llm_judge:
                judge_llm = judge_llm or live_client

    v_metrics = evaluate_validator(v_cases, llm=validator_llm, model=v_model)
    e_metrics = evaluate_explainer(
        e_cases,
        llm=explainer_llm,
        model=e_model,
        llm_judge=llm_judge,
        judge_llm=judge_llm,
        judge_model=j_model,
    )

    baseline_passed: bool | None = None
    regressions = []
    deltas: dict[str, float] = {}

    if baseline is not None:
        comparison = compare_baseline(
            v_metrics, e_metrics, baseline, mode=mode, threshold_override=threshold_override
        )
        baseline_passed = comparison.passed
        regressions = comparison.regressions
        deltas = comparison.deltas

    report = EvalReport(
        mode=mode,
        validator=v_metrics,
        explainer=e_metrics,
        synthetic_validator_cases=sum(1 for c in v_cases if c.synthetic),
        synthetic_explainer_cases=sum(1 for c in e_cases if c.synthetic),
        baseline_passed=baseline_passed,
        regressions=regressions,
        deltas=deltas,
    )
    return report, baseline


class ReadingEvalReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    solver: ReadingSolverMetrics
    explainer: ReadingExplainerMetrics


def run_reading_eval() -> ReadingEvalReport:
    """Run both Reading evaluations with the fake LLM."""
    return ReadingEvalReport(
        solver=evaluate_reading_solver(load_reading_solver_cases()),
        explainer=evaluate_reading_explainer(load_reading_explainer_cases()),
    )


def render_reading_markdown(report: ReadingEvalReport) -> str:
    """The Reading sections of the report. Same input, same text."""
    s, e = report.solver, report.explainer
    fallbacks = sum(e.fallback_reasons.values())
    lines = [
        "## Reading Solver Evaluation",
        "",
        "Fake mode only: the replies are canned, so these numbers test our rules, not a model. "
        "The agreement and fallback rates follow from the mix of cases.",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Prompts | `{s.prompt_version}` |",
        f"| Cases | {s.total} ({s.good_count} good, {s.bad_count} bad) |",
        f"| Precision (rejecting bad questions) | {s.precision:.2%} |",
        f"| Recall (rejecting bad questions) | {s.recall:.2%} |",
        f"| False-reject rate (on good questions) | {s.false_reject_rate:.2%} |",
        f"| Agreement rate (both solvers give the key) | {s.agreement_rate:.2%} |",
        "",
        "| Reject reason | Caught | Total |",
        "|---|---:|---:|",
        *(f"| `{name}` | {r.caught} | {r.total} |" for name, r in s.by_reason.items()),
        "",
        "## Reading Explainer Evaluation",
        "",
        "The checks are a simplified mirror of `Explainer.explain_reading` in `apps/api`, which "
        "`apps/pipeline` may not import (MASTER_CONTEXT §2).",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Prompt | `{e.prompt_version}` |",
        f"| Expected tag and fallback decision | {e.pass_rate:.2%} ({e.passed}/{e.total}) |",
        f"| Fallback rate | {e.fallback_rate:.2%} ({fallbacks}/{e.total}) |",
        "",
        "| Error tag | Passed | Total |",
        "|---|---:|---:|",
        *(f"| `{tag}` | {count.passed} | {count.total} |" for tag, count in e.by_tag.items()),
        "",
        "| Fallback reason | Cases |",
        "|---|---:|",
        *(f"| `{reason}` | {count} |" for reason, count in e.fallback_reasons.items()),
        "",
        "## Reading Failing Cases",
        "",
    ]
    rows: list[tuple[str, str, str, str]] = [
        (f.case_id, f.expected_reason or "accepted", f.actual_reason or "accepted", f.detail)
        for f in s.failures
    ]
    rows += [
        (
            f.case_id,
            f"{f.expected.tag} / {f.expected.fallback_reason or 'shown'}",
            f"{f.actual.tag} / {f.actual.fallback_reason or 'shown'}",
            f.detail,
        )
        for f in e.failures
    ]
    if not rows:
        return "\n".join([*lines, "None (0 failures)."]) + "\n"
    lines += ["| Case ID | Expected | Actual | Detail |", "|---|---|---|---|"]
    for case_id, expected, actual, detail in rows:
        cell = " ".join(detail.split()).replace("|", "\\|")
        lines.append(f"| `{case_id}` | `{expected}` | `{actual}` | {cell} |")
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m evals",
        description="Run Listening validator and explainer LLM evaluations.",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--fake",
        action="store_true",
        help="Run with deterministic FakeLLMClient stubs (default; used in CI).",
    )
    mode_group.add_argument(
        "--live",
        action="store_true",
        help="Run against the configured live LLM provider (manual only).",
    )
    parser.add_argument(
        "--llm-judge",
        action="store_true",
        default=False,
        help="Enable optional LLM-judge scoring on explainer outputs (off by default).",
    )
    parser.add_argument(
        "--validator-data",
        type=Path,
        default=DEFAULT_VALIDATOR_DATA,
        help="Path to labelled validator cases YAML.",
    )
    parser.add_argument(
        "--explainer-data",
        type=Path,
        default=DEFAULT_EXPLAINER_DATA,
        help="Path to labelled explainer cases YAML.",
    )
    parser.add_argument(
        "--baseline",
        type=Path,
        default=None,
        help=(
            "Path to stored baseline JSON (defaults to baseline.fake.json for --fake "
            "and baseline.live.json for --live)."
        ),
    )
    parser.add_argument(
        "--no-baseline",
        action="store_true",
        default=False,
        help="Skip baseline comparison.",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=None,
        help="Override allowed regression threshold for all metrics (e.g. 0.02).",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Write structured JSON report to this path.",
    )
    parser.add_argument(
        "--md-out",
        type=Path,
        default=None,
        help="Write Markdown report to this path.",
    )
    parser.add_argument(
        "--update-baseline",
        action="store_true",
        default=False,
        help="Overwrite --baseline with the current run's metrics.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.update_baseline and args.no_baseline:
        parser.error("--update-baseline cannot be combined with --no-baseline")
    mode: EvalMode = "live" if args.live else "fake"
    baseline_path: Path | None = (
        None if args.no_baseline else (args.baseline or default_baseline_path(mode))
    )

    try:
        report, baseline = run_eval(
            mode=mode,
            validator_data=args.validator_data,
            explainer_data=args.explainer_data,
            baseline_path=baseline_path,
            threshold_override=args.threshold,
            llm_judge=args.llm_judge,
        )

        if args.update_baseline and baseline_path is not None:
            new_baseline = baseline_from_report(report)
            save_baseline(baseline_path, new_baseline)
            baseline = new_baseline
            comparison = compare_baseline(
                report.validator,
                report.explainer,
                baseline,
                mode=mode,
                threshold_override=args.threshold,
            )
            report = report.model_copy(
                update={
                    "baseline_passed": comparison.passed,
                    "regressions": comparison.regressions,
                    "deltas": comparison.deltas,
                }
            )
    except BaselineModeMismatchError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    reading = run_reading_eval() if mode == "fake" else None

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
        if reading is not None:  # next to it: readers of the Listening file know a fixed shape
            args.json_out.with_suffix(".reading.json").write_text(
                reading.model_dump_json(indent=2) + "\n", encoding="utf-8"
            )

    markdown = render_markdown_report(report, baseline)
    if reading is not None:
        markdown += "\n" + render_reading_markdown(reading)
    if args.md_out is not None:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(markdown, encoding="utf-8")

    v = report.validator
    e = report.explainer
    print(
        f"[eval:{mode}] validator precision={v.precision:.2%} recall={v.recall:.2%} "
        f"false_reject={v.false_reject_rate:.2%} ({len(v.failures)} failures) | "
        f"explainer pass_rate={e.pass_rate:.2%} ({e.passed}/{e.total})"
    )
    failed: list[str] = []
    if reading is not None:
        failed += [f.case_id for f in reading.solver.failures]
        failed += [f.case_id for f in reading.explainer.failures]
        print(
            f"[eval:{mode}] reading solver recall={reading.solver.recall:.2%} "
            f"agreement={reading.solver.agreement_rate:.2%} | "
            f"reading explainer pass_rate={reading.explainer.pass_rate:.2%} "
            f"fallback_rate={reading.explainer.fallback_rate:.2%}"
        )
    for regression in report.regressions:
        print(f"REGRESSION: {regression.message}", file=sys.stderr)
    for case_id in failed:
        print(f"READING FAILURE: {case_id}", file=sys.stderr)
    return 1 if report.regressions or failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
