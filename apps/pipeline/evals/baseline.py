"""Baseline storage, regression detection, and Markdown/JSON report rendering (L-44)."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from evals.schemas import (
    BaselineMetrics,
    BaselineThresholds,
    EvalBaseline,
    EvalReport,
    ExplainerMetrics,
    Regression,
    ValidatorMetrics,
)

EvalMode = Literal["fake", "live"]

_DATA_DIR = Path(__file__).with_name("data")
DEFAULT_FAKE_BASELINE_PATH = _DATA_DIR / "baseline.fake.json"
DEFAULT_LIVE_BASELINE_PATH = _DATA_DIR / "baseline.live.json"
DEFAULT_BASELINE_PATH = DEFAULT_FAKE_BASELINE_PATH


class BaselineModeMismatchError(ValueError):
    """Raised when a baseline file's mode does not match the current evaluation mode."""


def default_baseline_path(mode: EvalMode) -> Path:
    """Return the per-mode baseline path (``baseline.fake.json`` or ``baseline.live.json``)."""
    return DEFAULT_LIVE_BASELINE_PATH if mode == "live" else DEFAULT_FAKE_BASELINE_PATH


def check_baseline_mode(baseline: EvalBaseline, mode: EvalMode) -> None:
    """Refuse to compare or overwrite a baseline whose ``mode`` differs from ``mode``."""
    if baseline.mode != mode:
        raise BaselineModeMismatchError(
            f"Baseline mode {baseline.mode!r} does not match eval mode {mode!r}; "
            f"use {default_baseline_path(mode).name} for {mode!r} runs."
        )


@dataclass(frozen=True)
class BaselineComparison:
    passed: bool
    regressions: list[Regression]
    deltas: dict[str, float]


def load_baseline(path: Path = DEFAULT_BASELINE_PATH) -> EvalBaseline:
    return EvalBaseline.model_validate_json(path.read_text(encoding="utf-8"))


def save_baseline(path: Path, baseline: EvalBaseline) -> None:
    if path.exists():
        check_baseline_mode(load_baseline(path), baseline.mode)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(baseline.model_dump_json(indent=2) + "\n", encoding="utf-8")


def baseline_from_report(
    report: EvalReport,
    *,
    description: str = "Stored golden-set baseline for validator and explainer evaluations.",
    thresholds: BaselineThresholds | None = None,
) -> EvalBaseline:
    return EvalBaseline(
        description=description,
        mode=report.mode,
        metrics=BaselineMetrics(
            validator_precision=report.validator.precision,
            validator_recall=report.validator.recall,
            validator_false_reject_rate=report.validator.false_reject_rate,
            explainer_pass_rate=report.explainer.pass_rate,
        ),
        thresholds=thresholds or BaselineThresholds(),
    )


def compare_baseline(
    validator: ValidatorMetrics,
    explainer: ExplainerMetrics,
    baseline: EvalBaseline,
    *,
    mode: EvalMode,
    threshold_override: float | None = None,
) -> BaselineComparison:
    """Compare current eval metrics against ``baseline`` and flag regressions beyond threshold."""
    check_baseline_mode(baseline, mode)
    t = baseline.thresholds
    max_precision_drop = t.max_precision_drop if threshold_override is None else threshold_override
    max_recall_drop = t.max_recall_drop if threshold_override is None else threshold_override
    max_frr_increase = (
        t.max_false_reject_increase if threshold_override is None else threshold_override
    )
    max_explainer_drop = (
        t.max_explainer_pass_rate_drop if threshold_override is None else threshold_override
    )

    deltas: dict[str, float] = {
        "validator_precision": round(validator.precision - baseline.metrics.validator_precision, 4),
        "validator_recall": round(validator.recall - baseline.metrics.validator_recall, 4),
        "validator_false_reject_rate": round(
            validator.false_reject_rate - baseline.metrics.validator_false_reject_rate, 4
        ),
        "explainer_pass_rate": round(explainer.pass_rate - baseline.metrics.explainer_pass_rate, 4),
    }

    regressions: list[Regression] = []
    # Higher is better
    higher_is_better = (
        (
            "validator_precision",
            baseline.metrics.validator_precision,
            validator.precision,
            max_precision_drop,
        ),
        (
            "validator_recall",
            baseline.metrics.validator_recall,
            validator.recall,
            max_recall_drop,
        ),
        (
            "explainer_pass_rate",
            baseline.metrics.explainer_pass_rate,
            explainer.pass_rate,
            max_explainer_drop,
        ),
    )
    for name, base_val, curr_val, allowed_drop in higher_is_better:
        drop = round(base_val - curr_val, 4)
        if drop > allowed_drop:
            regressions.append(
                Regression(
                    metric=name,
                    baseline=base_val,
                    current=curr_val,
                    delta=deltas[name],
                    threshold=allowed_drop,
                    message=(
                        f"{name} regressed from {base_val:.2%} to {curr_val:.2%} "
                        f"(drop {drop:.2%} > threshold {allowed_drop:.2%})"
                    ),
                )
            )

    # Lower is better
    frr_increase = round(
        validator.false_reject_rate - baseline.metrics.validator_false_reject_rate, 4
    )
    if frr_increase > max_frr_increase:
        regressions.append(
            Regression(
                metric="validator_false_reject_rate",
                baseline=baseline.metrics.validator_false_reject_rate,
                current=validator.false_reject_rate,
                delta=deltas["validator_false_reject_rate"],
                threshold=max_frr_increase,
                message=(
                    f"validator_false_reject_rate increased from "
                    f"{baseline.metrics.validator_false_reject_rate:.2%} to "
                    f"{validator.false_reject_rate:.2%} "
                    f"(+{frr_increase:.2%} > threshold {max_frr_increase:.2%})"
                ),
            )
        )

    return BaselineComparison(passed=not regressions, regressions=regressions, deltas=deltas)


def render_markdown_report(report: EvalReport, baseline: EvalBaseline | None = None) -> str:
    """Render a deterministic, human-readable Markdown report of eval scores and failures."""
    v = report.validator
    e = report.explainer

    status_label = "N/A (no baseline)"
    if report.baseline_passed is True:
        status_label = "PASS"
    elif report.baseline_passed is False:
        status_label = "FAIL (regression detected)"

    lines: list[str] = [
        "# LLM Evaluation Report (Listening Validator & Explainer)",
        "",
        "> Generated by `make eval` (`apps/pipeline/evals`). All golden-set cases are original "
        "and marked `synthetic: true` in `apps/pipeline/evals/data/*.yaml`.",
        ">",
        "> **Live explainer prompt note:** Because MASTER_CONTEXT §2 forbids `apps/pipeline` "
        "from importing `apps/api`, live explainer runs render `explain.v2.md` with a simplified "
        "`rulebook` line and generic `error_tag` placeholder rather than the full production "
        "API renderer (moving shared prompt rendering into `libs/core` is tracked as a separate "
        "follow-up). `no_wrong_answer_named` mirrors the production rule that throws away a "
        "reply naming the learner's answer, so its rate approximates the live fallback rate.",
        "",
        "## Run Summary",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Mode | `{report.mode}` |",
        f"| Validator prompt | `{v.prompt_version}` |",
        f"| Explainer prompt | `{e.prompt_version}` |",
        f"| Validator cases | {v.total} ({report.synthetic_validator_cases} synthetic) |",
        f"| Explainer cases | {e.total} ({report.synthetic_explainer_cases} synthetic) |",
        f"| LLM judge enabled | `{'yes' if e.llm_judge_enabled else 'no'}` |",
        f"| Regression gate | **{status_label}** |",
        "",
        "## Validator Evaluation",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Precision (rejecting bad questions) | {v.precision:.2%} |",
        f"| Recall (rejecting bad questions) | {v.recall:.2%} |",
        f"| False-reject rate (on good questions) | {v.false_reject_rate:.2%} |",
        f"| True positives (bad rejected) | {v.tp} / {v.bad_count} |",
        f"| False negatives (bad missed) | {v.fn} / {v.bad_count} |",
        f"| True negatives (good accepted) | {v.tn} / {v.good_count} |",
        f"| False positives (good rejected) | {v.fp} / {v.good_count} |",
        "",
        "### Validator Recall by Defect Type",
        "",
        "| Defect type | Caught | Total | Recall |",
        "|---|---:|---:|---:|",
    ]
    for defect, stats in v.by_defect.items():
        lines.append(f"| `{defect}` | {stats.caught} | {stats.total} | {stats.recall:.2%} |")

    lines += [
        "",
        "## Explainer Evaluation",
        "",
        "| Check | Pass rate |",
        "|---|---:|",
        f"| **Overall (all checks)** | **{e.pass_rate:.2%}** ({e.passed}/{e.total}) |",
    ]
    for check_name, rate in e.check_pass_rates.items():
        lines.append(f"| `{check_name}` | {rate:.2%} |")
    if e.llm_judge_enabled and e.llm_judge_avg_score is not None:
        pass_pct = f"{e.llm_judge_pass_rate:.2%}" if e.llm_judge_pass_rate is not None else "N/A"
        lines.append(
            f"| `llm_judge` (avg score / pass rate) | {e.llm_judge_avg_score:.2f} / {pass_pct} |"
        )

    if baseline is not None:
        lines += [
            "",
            "## Baseline Comparison",
            "",
            "| Metric | Baseline | Current | Delta | Max drift | Status |",
            "|---|---:|---:|---:|---:|---|",
        ]
        regressed_names = {r.metric for r in report.regressions}
        rows = (
            (
                "validator_precision",
                baseline.metrics.validator_precision,
                v.precision,
                baseline.thresholds.max_precision_drop,
            ),
            (
                "validator_recall",
                baseline.metrics.validator_recall,
                v.recall,
                baseline.thresholds.max_recall_drop,
            ),
            (
                "validator_false_reject_rate",
                baseline.metrics.validator_false_reject_rate,
                v.false_reject_rate,
                baseline.thresholds.max_false_reject_increase,
            ),
            (
                "explainer_pass_rate",
                baseline.metrics.explainer_pass_rate,
                e.pass_rate,
                baseline.thresholds.max_explainer_pass_rate_drop,
            ),
        )
        for metric, base_val, curr_val, max_drift in rows:
            delta = report.deltas.get(metric, round(curr_val - base_val, 4))
            status = "REGRESSION" if metric in regressed_names else "PASS"
            lines.append(
                f"| `{metric}` | {base_val:.2%} | {curr_val:.2%} | "
                f"{delta:+.2%} | {max_drift:.2%} | **{status}** |"
            )

    lines += ["", "## Failing Cases", "", "### Validator Failures", ""]
    if not v.failures:
        lines.append("None (0 failures).")
    else:
        lines += [
            "| Case ID | Label | Defect type | Reject codes | Detail |",
            "|---|---|---|---|---|",
        ]
        for failure in v.failures:
            codes = ", ".join(failure.reject_codes) or "(none)"
            defect_str = failure.defect_type or "-"
            lines.append(
                f"| `{failure.case_id}` | `{failure.label}` | `{defect_str}` | "
                f"`{codes}` | {_escape_cell(failure.detail)} |"
            )

    lines += ["", "### Explainer Failures", ""]
    if not e.failures:
        lines.append("None (0 failures).")
    else:
        lines += [
            "| Case ID | Type | Reason | Lang | Failed checks | Detail |",
            "|---|---|---|---|---|---|",
        ]
        for exp_failure in e.failures:
            checks = ", ".join(exp_failure.failed_checks)
            lines.append(
                f"| `{exp_failure.case_id}` | `{exp_failure.question_type.value}` | "
                f"`{exp_failure.reason_code.value}` | `{exp_failure.lang}` | "
                f"`{checks}` | {_escape_cell(exp_failure.detail)} |"
            )

    return "\n".join(lines) + "\n"


def _escape_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")
