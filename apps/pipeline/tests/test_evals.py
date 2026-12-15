"""L-44: LLM evaluation harness tests — datasets, validator, explainer, baseline, reports, CLI."""

from pathlib import Path
from typing import Any

import pytest
from evals.baseline import (
    DEFAULT_BASELINE_PATH,
    baseline_from_report,
    compare_baseline,
    load_baseline,
    render_markdown_report,
    save_baseline,
)
from evals.explainer_eval import (
    evaluate_explainer,
    load_explainer_cases,
    score_explanation,
)
from evals.runner import main, run_eval
from evals.schemas import (
    BaselineMetrics,
    BaselineThresholds,
    EvalBaseline,
    EvalReport,
    ExplainerMetrics,
    JudgeVerdict,
    ValidatorMetrics,
)
from evals.validator_eval import (
    evaluate_validator,
    load_validator_cases,
)
from validation import rules

from listening_core.llm.fake import FakeCall, FakeLLMClient
from listening_core.schemas.feedback import ErrorTag, Explanation

# --------------------------------------------------------------------------- dataset integrity


def test_validator_golden_dataset_has_60_synthetic_labelled_cases() -> None:
    cases = load_validator_cases()
    assert len(cases) == 60
    assert len({c.id for c in cases}) == 60
    assert all(c.synthetic for c in cases)

    good = [c for c in cases if c.label == "good"]
    bad = [c for c in cases if c.label == "bad"]
    assert len(good) == 30
    assert len(bad) == 30

    defects = {c.defect_type for c in bad}
    assert defects == {"wrong_key", "ambiguous", "leaked_wording", "missing_evidence"}
    assert {c.section_no for c in cases} == {1, 2, 3, 4}


def test_explainer_golden_dataset_has_30_synthetic_cases() -> None:
    cases = load_explainer_cases()
    assert len(cases) == 30
    assert len({c.id for c in cases}) == 30
    assert all(c.synthetic for c in cases)
    assert {"en", "bn"} == {c.lang for c in cases}
    assert len({c.question_type for c in cases}) >= 6
    assert len({c.reason_code for c in cases}) >= 5


# --------------------------------------------------------------------------- validator eval


def test_evaluate_validator_fake_mode_reports_metrics_and_defect_recall() -> None:
    cases = load_validator_cases()
    metrics = evaluate_validator(cases)

    assert metrics.total == 60
    assert metrics.good_count == 30
    assert metrics.bad_count == 30
    assert metrics.precision == 1.0
    assert metrics.recall == 1.0
    assert metrics.false_reject_rate == 0.0
    assert metrics.failures == []
    for defect in ("wrong_key", "ambiguous", "leaked_wording", "missing_evidence"):
        assert metrics.by_defect[defect].total >= 7
        assert metrics.by_defect[defect].recall == 1.0


def test_breaking_copies_transcript_rule_causes_validator_eval_and_baseline_to_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Human review check: break a validator rule and verify the eval catches the regression."""
    monkeypatch.setattr(rules, "copies_transcript", lambda _group, _source: [])

    report, baseline = run_eval(mode="fake")

    assert baseline is not None
    assert report.validator.by_defect["leaked_wording"].caught == 0
    assert report.validator.recall < 0.8
    assert len(report.validator.failures) == 7
    assert all(f.defect_type == "leaked_wording" for f in report.validator.failures)
    assert report.baseline_passed is False
    assert any(r.metric == "validator_recall" for r in report.regressions)

    markdown = render_markdown_report(report, baseline)
    assert "VAL-LEAK-01" in markdown
    assert "REGRESSION" in markdown


def test_breaking_evidence_not_found_rule_is_caught_by_eval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rules, "evidence_not_found", lambda _q, _entry: None)

    metrics = evaluate_validator(load_validator_cases())
    assert metrics.by_defect["missing_evidence"].caught == 0
    assert len(metrics.failures) == 7
    assert {f.case_id for f in metrics.failures} == {f"VAL-EVID-0{i}" for i in range(1, 8)}


# --------------------------------------------------------------------------- explainer eval


def test_score_explanation_catches_each_programmatic_failure() -> None:
    case = load_explainer_cases()[0]  # EXP-01: Greenfield -> Greenwood

    # Baseline good explanation passes all checks.
    good_outcome = score_explanation(case.fake_explanation, case)
    assert good_outcome.passed
    assert good_outcome.failed_names() == []

    # Missing correct answer.
    missing_key = case.fake_explanation.model_copy(
        update={"why_wrong": "You wrote the earlier surname mentioned by the caller."}
    )
    assert "mentions_correct_answer" in score_explanation(missing_key, case).failed_names()

    # Missing evidence quote and timestamp.
    missing_evidence = case.fake_explanation.model_copy(
        update={"where_in_audio": "Listen again near the beginning of the conversation."}
    )
    assert "references_evidence" in score_explanation(missing_evidence, case).failed_names()

    # Contradicts key by affirming learner's wrong answer.
    contradicts_learner = case.fake_explanation.model_copy(
        update={
            "why_wrong": (
                'Your answer is also correct, though the speaker prefers "Greenwood". '
                'The correct answer is "Greenwood".'
            )
        }
    )
    assert "no_contradiction" in score_explanation(contradicts_learner, case).failed_names()

    # Contradicts key by claiming a wrong word as correct.
    contradicts_key = case.fake_explanation.model_copy(
        update={
            "why_wrong": (
                'The correct answer is "Greenfield". Wait, the speaker also mentions "Greenwood".'
            )
        }
    )
    assert "no_contradiction" in score_explanation(contradicts_key, case).failed_names()

    # Exceeds length limits / empty field.
    too_long = case.fake_explanation.model_copy(update={"tip": "a" * 700})
    assert "within_length_limits" in score_explanation(too_long, case).failed_names()

    empty_tip = case.fake_explanation.model_copy(update={"tip": "   "})
    assert "within_length_limits" in score_explanation(empty_tip, case).failed_names()


def test_evaluate_explainer_fake_mode_default_does_not_call_llm_judge() -> None:
    cases = load_explainer_cases()
    judge = FakeLLMClient(
        {"JudgeVerdict": JudgeVerdict(faithful=True, helpful=True, score=1.0, reason="ok")}
    )

    metrics = evaluate_explainer(cases, llm_judge=False, judge_llm=judge)

    assert metrics.total == 30
    assert metrics.passed == 30
    assert metrics.pass_rate == 1.0
    assert metrics.llm_judge_enabled is False
    assert metrics.llm_judge_avg_score is None
    assert judge.calls == []


def test_evaluate_explainer_optional_llm_judge_records_scores_and_failures() -> None:
    cases = load_explainer_cases()[:3]

    def judge_reply(call: FakeCall) -> JudgeVerdict:
        if "Bramwell" in call.user:
            return JudgeVerdict(faithful=False, helpful=True, score=0.4, reason="Unfaithful claim.")
        return JudgeVerdict(faithful=True, helpful=True, score=0.9, reason="Clear and faithful.")

    judge = FakeLLMClient({"JudgeVerdict": judge_reply})
    metrics = evaluate_explainer(cases, llm_judge=True, judge_llm=judge)

    assert metrics.llm_judge_enabled is True
    assert len(judge.calls) == 3
    assert metrics.passed == 2
    assert metrics.failed == 1
    assert metrics.failures[0].case_id == "EXP-02"
    assert "llm_judge" in metrics.failures[0].failed_checks
    assert metrics.llm_judge_avg_score == pytest.approx(0.7333, abs=1e-3)
    assert metrics.llm_judge_pass_rate == pytest.approx(2 / 3, abs=1e-3)


def test_evaluate_explainer_lists_individual_failing_cases_when_llm_outputs_bad_reply() -> None:
    cases = load_explainer_cases()[:2]
    bad_llm = FakeLLMClient(
        {
            "Explanation": Explanation(
                why_wrong="Well done, your answer is correct!",
                where_in_audio="Somewhere in the audio.",
                tip="Keep going.",
                error_tag=ErrorTag.OTHER,
            )
        }
    )

    metrics = evaluate_explainer(cases, llm=bad_llm, model="fake-bad")
    assert metrics.passed == 0
    assert metrics.failed == 2
    assert [f.case_id for f in metrics.failures] == ["EXP-01", "EXP-02"]
    assert "no_contradiction" in metrics.failures[0].failed_checks
    assert "mentions_correct_answer" in metrics.failures[0].failed_checks


# --------------------------------------------------------------------------- baseline comparison


def _dummy_metrics(
    *,
    precision: float = 1.0,
    recall: float = 1.0,
    frr: float = 0.0,
    explainer_pass_rate: float = 1.0,
) -> tuple[ValidatorMetrics, ExplainerMetrics]:
    v = ValidatorMetrics(
        total=60,
        good_count=30,
        bad_count=30,
        tp=30,
        fp=0,
        tn=30,
        fn=0,
        precision=precision,
        recall=recall,
        false_reject_rate=frr,
        by_defect={},
        prompt_version="solver.v1",
        failures=[],
    )
    passed_count = round(30 * explainer_pass_rate)
    e = ExplainerMetrics(
        total=30,
        passed=passed_count,
        failed=30 - passed_count,
        pass_rate=explainer_pass_rate,
        check_pass_rates={},
        prompt_version="explain.v1",
        failures=[],
    )
    return v, e


def test_compare_baseline_passes_within_threshold_and_fails_on_regression() -> None:
    baseline = EvalBaseline(
        description="test baseline",
        metrics=BaselineMetrics(
            validator_precision=0.95,
            validator_recall=0.95,
            validator_false_reject_rate=0.05,
            explainer_pass_rate=0.95,
        ),
        thresholds=BaselineThresholds(
            max_precision_drop=0.02,
            max_recall_drop=0.02,
            max_false_reject_increase=0.02,
            max_explainer_pass_rate_drop=0.02,
        ),
    )

    # Slight drift within 2% threshold passes.
    v_ok, e_ok = _dummy_metrics(precision=0.93, recall=0.94, frr=0.07, explainer_pass_rate=0.93)
    ok = compare_baseline(v_ok, e_ok, baseline)
    assert ok.passed is True
    assert ok.regressions == []

    # Drop beyond 2% on every metric triggers all 4 regressions.
    v_bad, e_bad = _dummy_metrics(precision=0.90, recall=0.88, frr=0.10, explainer_pass_rate=0.85)
    bad = compare_baseline(v_bad, e_bad, baseline)
    assert bad.passed is False
    assert {r.metric for r in bad.regressions} == {
        "validator_precision",
        "validator_recall",
        "validator_false_reject_rate",
        "explainer_pass_rate",
    }


# --------------------------------------------------------------------------- report & CLI smoke


def test_cli_fake_mode_writes_json_and_markdown_reports_and_checks_baseline(
    tmp_path: Path,
) -> None:
    json_out = tmp_path / "eval.json"
    md_out = tmp_path / "eval.md"

    code = main(
        [
            "--fake",
            "--baseline",
            str(DEFAULT_BASELINE_PATH),
            "--json-out",
            str(json_out),
            "--md-out",
            str(md_out),
        ]
    )

    assert code == 0
    report = EvalReport.model_validate_json(json_out.read_text(encoding="utf-8"))
    assert report.mode == "fake"
    assert report.baseline_passed is True
    assert report.validator.total == 60
    assert report.explainer.total == 30

    md = md_out.read_text(encoding="utf-8")
    assert "## Validator Evaluation" in md
    assert "## Explainer Evaluation" in md
    assert "## Baseline Comparison" in md
    assert "## Failing Cases" in md
    assert "**PASS**" in md


def test_cli_exits_nonzero_when_regression_exceeds_threshold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rules, "copies_transcript", lambda _group, _source: [])
    md_out = tmp_path / "regressed.md"

    code = main(
        [
            "--fake",
            "--baseline",
            str(DEFAULT_BASELINE_PATH),
            "--threshold",
            "0.01",
            "--md-out",
            str(md_out),
        ]
    )

    assert code == 1
    md = md_out.read_text(encoding="utf-8")
    assert "FAIL (regression detected)" in md
    assert "VAL-LEAK-01" in md


def test_baseline_round_trip(tmp_path: Path) -> None:
    report, _ = run_eval(mode="fake", baseline_path=None)
    saved_path = tmp_path / "baseline.json"
    baseline = baseline_from_report(report)
    save_baseline(saved_path, baseline)

    loaded = load_baseline(saved_path)
    assert loaded == baseline
    assert loaded.metrics.validator_precision == report.validator.precision
    assert loaded.metrics.explainer_pass_rate == report.explainer.pass_rate


def test_stored_baseline_file_is_valid() -> None:
    baseline = load_baseline(DEFAULT_BASELINE_PATH)
    assert baseline.mode == "fake"
    assert baseline.metrics.validator_precision == 1.0
    assert baseline.metrics.validator_recall == 1.0
    assert baseline.metrics.validator_false_reject_rate == 0.0
    assert baseline.metrics.explainer_pass_rate == 1.0
    assert isinstance(baseline.thresholds.max_recall_drop, float)
    assert any(
        isinstance(v, float)
        for v in baseline.metrics.model_dump().values()
        if isinstance(v, (int, float))
    )
    _: Any = baseline
