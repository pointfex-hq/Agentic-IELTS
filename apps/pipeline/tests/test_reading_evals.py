"""R-25: Reading cases of the LLM evaluation harness (blind solvers and explainer, fake mode)."""

from collections import Counter
from pathlib import Path

import pytest
from evals import runner, validator_eval
from evals.explainer_eval import (
    READING_TAGS,
    ReadingExplainerCase,
    check_reading_reply,
    evaluate_reading_explainer,
    explain_reading_case,
    load_reading_explainer_cases,
)
from evals.runner import main, render_reading_markdown, run_reading_eval
from evals.schemas import EvalReport
from evals.validator_eval import (
    evaluate_reading_solver,
    load_reading_solver_cases,
)

from listening_core.grading import grade_attempt
from listening_core.llm.fake import FakeLLMClient
from listening_core.schemas.answers import ChoiceAnswer, TextAnswer
from listening_core.schemas.question_bank import is_text_answer


def _explainer_case(case_id: str) -> ReadingExplainerCase:
    return next(c for c in load_reading_explainer_cases() if c.id == case_id)


# --------------------------------------------------------------------------- datasets


def test_solver_cases_cover_every_required_kind() -> None:
    cases = load_reading_solver_cases()
    assert len(cases) >= 10
    assert len({c.id for c in cases}) == len(cases)
    assert all(c.synthetic for c in cases)
    kinds = Counter(c.expected_reason for c in cases)
    assert set(kinds) == {
        None,
        "solver_mismatch",
        "ambiguous",
        "tfng_disagreement",
        "rule_violation",
    }
    assert {"true_false_not_given", "yes_no_not_given"} <= {
        c.question_type for c in cases if c.expected_reason == "tfng_disagreement"
    }


def test_explainer_cases_cover_every_reading_tag_and_fallback() -> None:
    cases = load_reading_explainer_cases()
    assert len(cases) >= 10
    assert len({c.id for c in cases}) == len(cases)
    assert all(c.synthetic for c in cases)
    assert {c.expected_tag for c in cases if c.expected_fallback is None} == set(READING_TAGS)
    assert {c.expected_fallback for c in cases} >= {None, "llm_error", "names_wrong_answer"}


@pytest.mark.parametrize("case", load_reading_explainer_cases(), ids=lambda c: c.id)
def test_explainer_reason_codes_are_what_the_real_grader_returns(
    case: ReadingExplainerCase,
) -> None:
    group = validator_eval.build_reading_group(case)
    question = group.questions[0]
    response = case.learner_answer or ""
    answer = (
        TextAnswer(text=response) if is_text_answer(group.type) else ChoiceAnswer(choice=response)
    )
    [grade] = grade_attempt([group], {question.id: answer})
    assert grade.reason_code == case.reason_code


# --------------------------------------------------------------------------- solver


def test_reading_solver_eval_matches_every_label() -> None:
    cases = load_reading_solver_cases()
    metrics = evaluate_reading_solver(cases)
    good = sum(c.expected_reason is None for c in cases)

    assert metrics.failures == []
    assert (metrics.total, metrics.good_count) == (len(cases), good)
    assert (metrics.precision, metrics.recall, metrics.false_reject_rate) == (1.0, 1.0, 0.0)
    assert metrics.prompt_version == "solver.v1 + solver_skeptic.v1"
    # Agreement counts keys only: an ambiguous or badly evidenced question can still agree.
    disagree = sum(c.expected_reason in ("solver_mismatch", "tfng_disagreement") for c in cases)
    assert metrics.agreement_rate == round((len(cases) - disagree) / len(cases), 4)


def test_reading_solver_eval_notices_a_lost_not_given_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("evals.validator_eval.reading_solver_node._NOT_GIVEN_MIX_UPS", ())
    metrics = evaluate_reading_solver(load_reading_solver_cases())
    assert metrics.by_reason["tfng_disagreement"].caught == 0
    assert {f.expected_reason for f in metrics.failures} == {"tfng_disagreement"}
    assert {f.actual_reason for f in metrics.failures} == {"solver_mismatch"}


def test_reading_solver_eval_reports_missed_and_false_rejects() -> None:
    cases = {c.expected_reason: c for c in load_reading_solver_cases()}
    good, wrong = cases[None], cases["solver_mismatch"]
    # Swap the labels: the good question now looks missed and the bad one falsely rejected.
    metrics = evaluate_reading_solver(
        [
            good.model_copy(update={"expected_reason": "solver_mismatch"}),
            wrong.model_copy(update={"expected_reason": None}),
        ]
    )
    assert (metrics.precision, metrics.recall, metrics.false_reject_rate) == (0.0, 0.0, 1.0)
    assert [f.case_id for f in metrics.failures] == [good.id, wrong.id]


# --------------------------------------------------------------------------- explainer


def test_reading_explainer_eval_matches_every_label() -> None:
    cases = load_reading_explainer_cases()
    metrics = evaluate_reading_explainer(cases)
    fallbacks = sum(c.expected_fallback is not None for c in cases)

    assert metrics.failures == []
    assert (metrics.total, metrics.passed, metrics.pass_rate) == (len(cases), len(cases), 1.0)
    assert metrics.fallback_rate == round(fallbacks / len(cases), 4)
    assert sum(metrics.fallback_reasons.values()) == fallbacks
    assert metrics.prompt_version == "reading_explainer.v1"


def test_a_rule_tag_replaces_the_tag_of_the_llm() -> None:
    case = _explainer_case("RE-TAG-SPELLING")
    assert case.fake_reply is not None and case.fake_reply.error_tag == "other"
    assert explain_reading_case(case).tag == "spelling"


def test_a_marking_rule_never_reaches_the_llm() -> None:
    case = _explainer_case("RE-FALLBACK-MARKING-RULE")
    llm = FakeLLMClient({})
    assert explain_reading_case(case, llm=llm).fallback_reason == "marking_rule"
    assert llm.calls == []


def test_the_prompt_holds_the_passage_and_the_answer_sentence() -> None:
    case = _explainer_case("RE-TAG-DISTRACTOR")
    llm = FakeLLMClient({"ReadingExplanation": lambda _call: case.fake_reply or {}})
    explain_reading_case(case, llm=llm)
    user = llm.last_call.user
    assert 'The correct answer is "boat".' in user
    assert "[B] The first wheel" in user
    assert "${" not in user + llm.last_call.system


@pytest.mark.parametrize(
    ("field", "text", "problem"),
    [
        ("tip", " ", "empty_field"),
        ("tip", "Read on. " * 200, "too_long"),
        ("why_wrong", "The passage mentions two kinds of transport.", "missing_correct_answer"),
        ("tip", 'The right answer is "road".', "contradicts_answer_key"),
        ("tip", "Check your answer again.", "names_wrong_answer"),
        ("tip", "The word carts belongs to the lane.", "names_wrong_answer"),
        ("where_in_passage", "See paragraph A.", "wrong_paragraph"),
        ("where_in_passage", "See the middle of the text.", "wrong_paragraph"),
        ("tip", 'Look for "goods were sent along the river".', "quote_not_in_passage"),
        ("tip", 'Look for "lane to the village was too soft".', None),
        (
            "tip",
            'Note "needed far less repair, and the owner was soon able to grind barley as".',
            "quote_not_in_passage",  # word for word, but longer than 12 words
        ),
    ],
)
def test_reply_checks(field: str, text: str, problem: str | None) -> None:
    case = _explainer_case("RE-TAG-DISTRACTOR")
    assert case.fake_reply is not None
    assert check_reading_reply(case.fake_reply, case) is None
    reply = case.fake_reply.model_copy(update={field: text})
    assert check_reading_reply(reply, case) == problem


@pytest.mark.parametrize(
    ("case_id", "tip", "problem"),
    [
        ("RE-TAG-TFNG", "This would only be false if the text denied it.", "names_wrong_answer"),
        ("RE-TAG-MAIN-IDEA", "Heading ii covers another paragraph.", "names_wrong_answer"),
        ("RE-TAG-PARAPHRASE", "Option A is about weight.", "names_wrong_answer"),
        ("RE-TAG-PARAPHRASE", "A good reader checks synonyms.", None),
    ],
)
def test_reply_checks_find_wrong_options(case_id: str, tip: str, problem: str | None) -> None:
    case = _explainer_case(case_id)
    assert case.fake_reply is not None
    reply = case.fake_reply.model_copy(update={"tip": tip})
    assert check_reading_reply(reply, case) == problem


# --------------------------------------------------------------------------- runner and report


def test_make_eval_command_writes_the_reading_sections(tmp_path: Path) -> None:
    json_out, md_out = tmp_path / "eval.json", tmp_path / "eval.md"
    assert main(["--fake", "--json-out", str(json_out), "--md-out", str(md_out)]) == 0

    markdown = md_out.read_text(encoding="utf-8")
    assert "## Validator Evaluation" in markdown  # Listening is still there, before Reading
    assert markdown.index("## Failing Cases") < markdown.index("## Reading Solver Evaluation")
    assert "## Reading Explainer Evaluation" in markdown
    assert "Agreement rate" in markdown and "Fallback rate" in markdown

    EvalReport.model_validate_json(json_out.read_text(encoding="utf-8"))  # shape unchanged
    saved = runner.ReadingEvalReport.model_validate_json(
        (tmp_path / "eval.reading.json").read_text(encoding="utf-8")
    )
    assert saved == run_reading_eval()


def test_the_committed_report_is_up_to_date() -> None:
    report = Path(__file__).resolve().parents[3] / "docs" / "reports" / "llm-evals.md"
    assert render_reading_markdown(run_reading_eval()) in report.read_text(encoding="utf-8")


def test_a_reading_failure_fails_the_run_and_is_listed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("evals.validator_eval.reading_solver_node._NOT_GIVEN_MIX_UPS", ())
    md_out = tmp_path / "eval.md"
    assert main(["--fake", "--md-out", str(md_out)]) == 1
    assert "READING FAILURE: RS-NG-01" in capsys.readouterr().err
    assert "| `RS-NG-01` | `tfng_disagreement` | `solver_mismatch` |" in md_out.read_text(
        encoding="utf-8"
    )


def test_a_live_run_leaves_the_reading_cases_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listening, baseline = runner.run_eval(mode="fake")
    live = listening.model_copy(update={"mode": "live"})
    monkeypatch.setattr(runner, "run_eval", lambda **_kwargs: (live, baseline))
    monkeypatch.setattr(runner, "run_reading_eval", lambda: pytest.fail("Reading is fake only"))
    md_out = tmp_path / "eval.md"
    assert main(["--live", "--no-baseline", "--md-out", str(md_out)]) == 0
    assert "Reading Solver Evaluation" not in md_out.read_text(encoding="utf-8")
