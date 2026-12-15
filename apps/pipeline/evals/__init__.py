"""LLM evaluation harness for the Listening validator and explainer (MASTER_CONTEXT §14, L-44)."""

from evals.baseline import (
    DEFAULT_BASELINE_PATH,
    BaselineComparison,
    compare_baseline,
    load_baseline,
    render_markdown_report,
)
from evals.explainer_eval import DEFAULT_EXPLAINER_DATA, evaluate_explainer, load_explainer_cases
from evals.schemas import (
    BaselineMetrics,
    BaselineThresholds,
    EvalBaseline,
    EvalReport,
    ExplainerCase,
    ExplainerCaseFailure,
    ExplainerMetrics,
    JudgeVerdict,
    Regression,
    ValidatorCase,
    ValidatorCaseFailure,
    ValidatorDefectType,
    ValidatorMetrics,
)
from evals.validator_eval import DEFAULT_VALIDATOR_DATA, evaluate_validator, load_validator_cases

__all__ = [
    "DEFAULT_BASELINE_PATH",
    "DEFAULT_EXPLAINER_DATA",
    "DEFAULT_VALIDATOR_DATA",
    "BaselineComparison",
    "BaselineMetrics",
    "BaselineThresholds",
    "EvalBaseline",
    "EvalReport",
    "ExplainerCase",
    "ExplainerCaseFailure",
    "ExplainerMetrics",
    "JudgeVerdict",
    "Regression",
    "ValidatorCase",
    "ValidatorCaseFailure",
    "ValidatorDefectType",
    "ValidatorMetrics",
    "compare_baseline",
    "evaluate_explainer",
    "evaluate_validator",
    "load_baseline",
    "load_explainer_cases",
    "load_validator_cases",
    "render_markdown_report",
]
