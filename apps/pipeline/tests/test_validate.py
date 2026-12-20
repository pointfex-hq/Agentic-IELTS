import logging
import re
from collections.abc import Mapping, Sequence
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType
from typing import Any
from uuid import UUID

import pytest
from pydantic import BaseModel, SecretStr
from validation import rules
from validation.rules import RejectCode

from listening_core.config import LLMSettings
from listening_core.grading import grade_question
from listening_core.llm.fake import FakeCall, FakeLLMClient
from listening_core.schemas.answers import TextAnswer
from listening_core.schemas.question_bank import QuestionGroup
from listening_core.schemas.transcript import Segment, Transcript

_NODES = Path(__file__).resolve().parents[1] / "nodes"


def _load(name: str) -> ModuleType:
    spec = spec_from_file_location(name, _NODES / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


vs = _load("validate_solver")
ke = _load("extract_keys_evidence")  # L-15: the input groups are its real KeyedGroup objects
gq = _load("generate_questions")  # L-14: reads the feedback on the next attempt

_TURNS = [
    (0, "Clerk", "Good afternoon, Lakeside Holiday Cottages, how can I help?"),
    (6, "Caller", "Hi, I'd like to reserve a cottage for seven nights in August."),
    (12, "Clerk", "Could I take your surname, please?"),
    (18, "Caller", "It's Okafor, that's O-K-A-F-O-R."),
    (24, "Clerk", "You'd arrive on the ninth? Sorry, no, the eleventh of August."),
    (30, "Caller", "That's right. We'll need the cottage with the larger garden."),
    (36, "Clerk", "Then it's the Willow cottage, not the Beech one, which is smaller."),
    (42, "Clerk", "The key box is by the gate, and parking is behind the barn."),
    (48, "Caller", "Do I pay by card? Clerk: No, it's cash only, on arrival."),
]
TRANSCRIPT = Transcript(
    audio_id=UUID("00000000-0000-4000-8000-000000000016"),
    source="script_aligned",
    segments=[
        Segment(start_s=start, end_s=start + 5.0, speaker=speaker, text=text, words=[])
        for start, speaker, text in _TURNS
    ],
)
SOURCE = "\n".join(segment.text for segment in TRANSCRIPT.segments)


def _uuid(n: int) -> UUID:
    return UUID(f"00000000-0000-4000-8000-{n:012d}")


def _question(
    n: int, qtype: str, prompt: dict[str, str], key: str | list[str], **extra: Any
) -> dict[str, Any]:
    text = qtype not in {
        "mcq_single",
        "mcq_multi",
        "matching",
        "map_labelling",
        "plan_labelling",
        "diagram_labelling",
    }
    return {
        "id": str(_uuid(100 + n)),
        "number": n,
        "type": qtype,
        "prompt": prompt,
        "correct_answer": key,
        "accepted_answers": extra.pop("accepted", [key]) if text else [],
        "evidence": {"start_s": 0.0, "end_s": 5.0, "quote": extra.pop("quote", "Good afternoon")},
        "distractor_note": extra.pop("note", None),
        **extra,
    }


def form_group(keys: Mapping[int, str] | None = None, **extra: Any) -> QuestionGroup:
    k = {1: "Okafor", 2: "7", 3: "Willow", **(keys or {})}
    q = [
        _question(1, "form_completion", {"label": "Surname"}, k[1]),
        _question(2, "form_completion", {"label": "Number of nights"}, k[2], accepted=[k[2]]),
        _question(
            3, "form_completion", {"label": "Cottage"}, k[3], note="The Beech cottage is smaller."
        ),
    ]
    template = "\n".join(f"- {item['prompt']['label']}: {{{{Q:{item['id']}}}}}" for item in q)
    return QuestionGroup.model_validate(
        {
            "id": str(_uuid(1)),
            "type": "form_completion",
            "instructions": "Complete the form. Write ONE WORD AND/OR A NUMBER for each answer.",
            "word_limit": {"max_words": 1, "allow_number": True},
            "options": None,
            "n_correct": None,
            "image_key": None,
            "template": extra.pop("template", template),
            "questions": extra.pop("questions", q),
            **extra,
        }
    )


def mcq_group(
    number: int, key: str, stem: str = "Why does the caller choose the cottage?"
) -> QuestionGroup:
    return QuestionGroup.model_validate(
        {
            "id": str(_uuid(10 + number)),
            "type": "mcq_single",
            "instructions": "Choose the correct letter, A, B or C.",
            "word_limit": None,
            "options": [
                {"key": "A", "text": "It is cheaper."},
                {"key": "B", "text": "It has a bigger garden."},
                {"key": "C", "text": "It is nearer the lake."},
            ],
            "n_correct": None,
            "image_key": None,
            "template": None,
            "questions": [_question(number, "mcq_single", {"stem": stem}, key)],
        }
    )


def multi_group() -> QuestionGroup:
    return QuestionGroup.model_validate(
        {
            "id": str(_uuid(30)),
            "type": "mcq_multi",
            "instructions": "Choose TWO letters, A-E.",
            "word_limit": None,
            "options": [{"key": k, "text": f"Option {k}"} for k in "ABCDE"],
            "n_correct": 2,
            "image_key": None,
            "template": None,
            "questions": [
                _question(5, "mcq_multi", {"stem": "Which TWO things are free?"}, "A"),
                _question(6, "mcq_multi", {"stem": "Which TWO things are free?"}, "C"),
            ],
        }
    )


def map_group(keys: Sequence[str] = ("A", "C")) -> QuestionGroup:
    return QuestionGroup.model_validate(
        {
            "id": str(_uuid(40)),
            "type": "map_labelling",
            "instructions": "Label the map below. Choose the correct letter, A-D.",
            "word_limit": None,
            "options": [{"key": k, "text": f"Location {k}"} for k in "ABCD"],
            "n_correct": None,
            "image_key": "placeholders/map.png",
            "template": None,
            "questions": [
                _question(7, "map_labelling", {"item": "Key box"}, keys[0]),
                _question(8, "map_labelling", {"item": "Parking"}, keys[1]),
            ],
        }
    )


def keyed(group: QuestionGroup, validation: Mapping[UUID, dict[str, Any]] | None = None) -> Any:
    return ke.KeyedGroup(
        group=group, validation=dict(validation or {}), prompt_versions={"keys_evidence": 1}
    )


def answer(
    number: int,
    text: str,
    *,
    confidence: float = 0.9,
    ambiguous: bool = False,
    why: str | None = None,
) -> dict[str, Any]:
    return {
        "number": number,
        "answer": text,
        "confidence": confidence,
        "ambiguous": ambiguous,
        "ambiguity_reason": why,
    }


GOOD = {1: answer(1, "Okafor"), 2: answer(2, "seven"), 3: answer(3, "willow")}


def solver(answers: Mapping[int, dict[str, Any]]) -> FakeLLMClient:
    """Fake solver: answers the question numbers that appear in the prompt."""

    def respond(call: FakeCall) -> dict[str, Any]:
        numbers = [int(n) for n in re.findall(r'"number": (\d+)', call.user)]
        return {"answers": [answers[n] for n in numbers]}

    return FakeLLMClient({"SolverAnswers": respond})


def run(
    groups: Sequence[Any], answers: Mapping[int, dict[str, Any]]
) -> tuple[list[Any], Any, FakeLLMClient]:
    fake = solver(answers)
    updated, result = vs.validate_section(fake, groups, TRANSCRIPT, model="solver-model")
    return updated, result, fake


def report(groups: Sequence[Any], number: int) -> dict[str, Any]:
    for item in groups:
        for question in item.group.questions:
            if question.number == number:
                entry: dict[str, Any] = item.validation[question.id]
                return entry
    raise AssertionError(number)


def codes(groups: Sequence[Any], number: int) -> list[str]:
    return [reason["code"] for reason in report(groups, number)["reasons"]]


# ---------------------------------------------------------------- solver matches / mismatches


@pytest.mark.parametrize("both", ["AC", "A, C", "C and A", "(A) (C)"])
def test_solver_may_give_the_whole_set_for_a_choose_two_group(both: str) -> None:
    _, result, _ = run([keyed(multi_group())], {5: answer(5, both), 6: answer(6, both)})
    assert result.passed


@pytest.mark.parametrize("pair", [("AB", "AB"), ("A", "A"), ("ABC", "ABC"), ("AC", "AB")])
def test_a_wrong_or_unclear_set_is_still_rejected(pair: tuple[str, str]) -> None:
    _, result, _ = run([keyed(multi_group())], {5: answer(5, pair[0]), 6: answer(6, pair[1])})
    assert not result.passed


def test_validate_matching_solver_validates_every_question() -> None:
    groups, result, fake = run(
        [keyed(form_group()), keyed(mcq_group(4, "B"))], {**GOOD, 4: answer(4, "b")}
    )

    assert result.passed is True
    assert result.feedback == []
    assert result.metrics.rejected == 0 and result.metrics.reject_rate == 0.0
    assert [q.status for g in groups for q in g.group.questions] == ["validated"] * 4
    assert report(groups, 2) == {
        "passed": True,
        "reasons": [],
        "solver_answer": "seven",
        "confidence": 0.9,
    }
    assert groups[0].prompt_versions == {"keys_evidence": 1, "solver": 1}
    assert result.prompt_version == {"solver": 1}
    assert len(fake.calls) == 1
    call = fake.last_call
    assert (call.schema_name, call.model, call.temperature) == (
        "SolverAnswers",
        "solver-model",
        0.0,
    )


def test_validate_rejects_a_solver_mismatch_and_keeps_its_group_in_draft() -> None:
    wrong = {**GOOD, 3: answer(3, "Beech", confidence=0.6)}
    groups, result, _ = run(
        [keyed(form_group()), keyed(mcq_group(4, "B"))], {**wrong, 4: answer(4, "B")}
    )

    assert result.passed is False
    assert codes(groups, 3) == ["solver_mismatch"]
    assert report(groups, 3)["passed"] is False and report(groups, 3)["solver_answer"] == "Beech"
    assert report(groups, 1)["passed"] is True
    assert [q.status for q in groups[0].group.questions] == ["draft"] * 3
    assert [q.status for q in groups[1].group.questions] == ["validated"]
    assert result.feedback == [
        "Question 3 (form_completion, 'Cottage'): solver_mismatch: a solver who never saw the "
        "key answered 'Beech' (graded wrong), but the key is 'Willow'. Make the audio lead to "
        "exactly one answer (R-GEN-06)."
    ]


def test_validate_rejects_a_key_broken_on_purpose() -> None:
    # Human checklist: change a key; the solver still answers from the audio.
    broken = form_group({3: "Beech"})
    groups, result, _ = run([keyed(broken)], GOOD)
    assert codes(groups, 3) == ["solver_mismatch"]
    assert "the key is 'Beech'" in result.feedback[0]


def test_validate_reports_a_blank_and_a_near_miss_as_mismatches() -> None:
    groups, result, _ = run(
        [keyed(form_group())], {**GOOD, 1: answer(1, " "), 3: answer(3, "Wilow")}
    )
    assert codes(groups, 1) == codes(groups, 3) == ["solver_mismatch"]
    assert "solver who never saw the key gave no answer" in result.feedback[0]
    assert "answered 'Wilow' (graded spelling_near_miss)" in result.feedback[1]


def test_validate_grades_mcq_multi_slots_as_a_set() -> None:
    swapped = {5: answer(5, "C"), 6: answer(6, "A")}
    groups, result, _ = run([keyed(multi_group())], swapped)
    assert result.passed is True

    repeated = {5: answer(5, "A"), 6: answer(6, "A")}
    groups, result, _ = run([keyed(multi_group())], repeated)
    assert codes(groups, 5) == [] and codes(groups, 6) == ["solver_mismatch"]


@pytest.mark.parametrize(
    ("raw", "key"),
    [
        ("B", "B"),
        (" b ", "B"),
        ("B.", "B"),
        ("(B)", "B"),
        ("B) It has a bigger garden.", "B"),
        ("(b) It has a bigger garden.", "B"),
        ("B: bigger garden", "B"),
        ("A bigger garden", "A bigger garden"),
        ("A, C", "A, C"),
        ("AB", "AB"),
        ("", ""),
    ],
)
def test_choice_key_reads_only_a_labelled_letter(raw: str, key: str) -> None:
    assert vs.choice_key(raw) == key


def test_validate_accepts_a_letter_written_with_its_option_text() -> None:
    groups, result, _ = run(
        [keyed(mcq_group(4, "B"))], {4: answer(4, "B) It has a bigger garden.")}
    )
    assert result.passed is True
    assert report(groups, 4)["solver_answer"] == "B) It has a bigger garden."

    groups, result, _ = run([keyed(mcq_group(4, "A"))], {4: answer(4, "A bigger garden")})
    assert codes(groups, 4) == ["solver_mismatch"]


def test_validate_refuses_an_empty_section() -> None:
    with pytest.raises(ValueError, match="at least one question"):
        vs.validate_section(solver({}), [], TRANSCRIPT, model="m")


# ---------------------------------------------------------------- ambiguity


def test_validate_rejects_an_ambiguous_question_even_when_the_answer_matches() -> None:
    unsure = {
        **GOOD,
        3: answer(3, "Willow", confidence=0.4, ambiguous=True, why="Beech is also named"),
    }
    groups, result, _ = run([keyed(form_group())], unsure)

    assert codes(groups, 3) == ["ambiguous"]
    assert report(groups, 3)["confidence"] == 0.4
    assert "the solver found it ambiguous: Beech is also named." in result.feedback[0]


def test_ambiguous_rule_needs_the_flag() -> None:
    question = form_group().questions[0]
    assert rules.ambiguous(question, False, "anything") is None
    finding = rules.ambiguous(question, True, None)
    assert finding is not None and "no reason given" in finding.reason.detail


# ---------------------------------------------------------------- the solver never sees a key


def test_solver_prompt_has_no_keys_accepted_answers_evidence_or_notes() -> None:
    group = _secret_group()
    fake = solver({**GOOD, 3: answer(3, "Willow")})
    vs.validate_section(fake, [keyed(group)], TRANSCRIPT, model="m")
    prompt = fake.last_call.system + fake.last_call.user

    for leak in ("Zebrawood", "Zebra-wood", "Secret quote", "Secret distractor note"):
        assert leak not in prompt
    for field in (
        "correct_answer",
        "accepted_answers",
        "evidence",
        "distractor_note",
        "difficulty",
    ):
        assert field not in prompt
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-", prompt)
    assert "- Cottage: [Q3]" in prompt
    assert "[00:36] Clerk: Then it's the Willow cottage" in prompt


def _secret_group() -> QuestionGroup:
    data = form_group().model_dump(mode="json")
    secret = data["questions"][2]
    secret.update(
        correct_answer="Zebrawood",
        accepted_answers=["Zebrawood", "Zebra-wood"],
        evidence={"start_s": 36.0, "end_s": 41.0, "quote": "Secret quote"},
        distractor_note="Secret distractor note",
    )
    return QuestionGroup.model_validate(data)


# ---------------------------------------------------------------- labelling and solver output


def test_labelling_is_checked_by_rules_but_not_sent_to_the_solver() -> None:
    groups, result, fake = run([keyed(map_group())], {})
    assert fake.calls == []
    assert result.passed is True
    assert result.prompt_version == {}
    assert groups[0].prompt_versions == {"keys_evidence": 1}
    assert report(groups, 7) == {
        "passed": True,
        "reasons": [],
        "solver_answer": None,
        "confidence": None,
    }

    groups, result, fake = run([keyed(form_group()), keyed(map_group(("B", "B")))], GOOD)
    assert re.findall(r'"number": (\d+)', fake.last_call.user) == ["1", "2", "3"]
    assert codes(groups, 7) == codes(groups, 8) == ["duplicate_answer_in_group"]


def test_wrong_solver_numbers_raise() -> None:
    fake = FakeLLMClient({"SolverAnswers": {"answers": [GOOD[1], GOOD[1]]}})
    with pytest.raises(vs.SolverOutputError, match=r"\[1, 2, 3\]"):
        vs.validate_section(fake, [keyed(form_group())], TRANSCRIPT, model="m")


def test_solver_model_prefers_the_validator_model() -> None:
    settings = LLMSettings(
        provider="fake", api_key=SecretStr(""), model_generator="gen", model_validator="val"
    )
    assert vs.solver_model(settings) == "val"
    assert vs.solver_model(settings.model_copy(update={"model_validator": ""})) == "gen"
    with pytest.raises(ValueError, match="LLM_MODEL_VALIDATOR"):
        vs.solver_model(settings.model_copy(update={"model_validator": "", "model_generator": ""}))


# ---------------------------------------------------------------- reject rules, one by one


def test_rule_evidence_not_found_reads_the_l15_flag() -> None:
    question = form_group().questions[0]
    assert rules.evidence_not_found(question, {}) is None
    assert rules.evidence_not_found(question, {"notes": ["x"]}) is None
    finding = rules.evidence_not_found(question, {"error": "evidence_not_found", "message": "m"})
    assert finding is not None and finding.reason.code == RejectCode.EVIDENCE_NOT_FOUND
    assert finding.question_ids == (question.id,)


def test_validate_rejects_evidence_not_found_and_keeps_l15_notes() -> None:
    group = form_group()
    flagged = {
        group.questions[0].id: {"error": "evidence_not_found", "message": "m", "notes": ["n"]}
    }
    groups, result, _ = run([keyed(group, flagged)], GOOD)
    entry = report(groups, 1)
    assert [r["code"] for r in entry["reasons"]] == ["evidence_not_found"]
    assert entry["notes"] == ["n"] and entry["error"] == "evidence_not_found"
    assert "R-GEN-16" in result.feedback[0]


@pytest.mark.parametrize(
    ("key", "limit", "rejected"),
    [
        ("Willow cottage", {"max_words": 1, "allow_number": True}, True),
        ("11 August", {"max_words": 1, "allow_number": True}, False),
        ("11 August", {"max_words": 1, "allow_number": False}, True),
        ("half-price", {"max_words": 1, "allow_number": False}, False),
    ],
)
def test_rule_answer_violates_word_limit(key: str, limit: dict[str, Any], rejected: bool) -> None:
    group = form_group({1: key}, word_limit=limit)
    finding = rules.answer_violates_word_limit(group.questions[0], group)
    assert (finding is not None) is rejected
    if finding is not None:
        assert finding.reason.code == RejectCode.ANSWER_VIOLATES_WORD_LIMIT
        assert "R-GEN-09" in finding.reason.detail


def test_rule_answer_violates_word_limit_ignores_choice_questions() -> None:
    group = mcq_group(4, "B")
    assert rules.answer_violates_word_limit(group.questions[0], group) is None


def test_rule_copies_transcript_rejects_a_copied_prompt_or_the_whole_group() -> None:
    copied_label = "the cottage with the larger garden. Then it's the Willow"
    data = form_group().model_dump(mode="json")
    data["questions"][0]["prompt"] = {"label": copied_label}
    group = QuestionGroup.model_validate(data)
    findings = rules.copies_transcript(group, SOURCE)
    assert [f.question_ids for f in findings] == [(group.questions[0].id,)]
    assert findings[0].reason.code == RejectCode.COPIES_TRANSCRIPT
    assert "'the cottage with the larger garden then its the willow'" in findings[0].reason.detail

    template = (
        f"Hi, I'd like to reserve a cottage for seven nights: {{{{Q:{group.questions[0].id}}}}}"
    )
    copied_template = form_group(
        template=template + "".join(f" {{{{Q:{q.id}}}}}" for q in group.questions[1:])
    )
    findings = rules.copies_transcript(copied_template, SOURCE)
    assert [len(f.question_ids) for f in findings] == [3]

    assert rules.copies_transcript(form_group(), SOURCE) == []


def test_copied_ngrams_matches_the_l14_helper() -> None:
    cases = [
        ("the cottage with the larger garden. Then it's the Willow", SOURCE),
        ("Its the Willow COTTAGE, not the Beech one, which is smaller!", SOURCE),
        ("seven nights in August", SOURCE),
        ("", SOURCE),
        (
            "café au lait every morning at the station before work",
            "Café au lait every morning at the station before work.",
        ),
    ]
    for text, source in cases:
        assert rules.copied_ngrams(text, source) == gq.copied_ngrams(text, source)
    assert rules.COPY_LIMIT_WORDS == gq.COPY_LIMIT_WORDS


@pytest.mark.parametrize(
    ("keys", "duplicates"),
    [
        ({3: "Okafor"}, [(1, 3)]),
        ({2: "seven", 3: "7"}, [(2, 3)]),  # the grader treats 7 and seven as one answer
        ({3: "okafor"}, [(1, 3)]),
        ({}, []),
    ],
)
def test_rule_duplicate_answer_in_text_groups(
    keys: dict[int, str], duplicates: list[tuple[int, ...]]
) -> None:
    findings = rules.duplicate_answers(form_group(keys))
    assert [tuple(_number(qid) for qid in f.question_ids) for f in findings] == duplicates
    assert all(f.reason.code == RejectCode.DUPLICATE_ANSWER_IN_GROUP for f in findings)


def test_rule_duplicate_answer_in_choice_groups_respects_allow_reuse() -> None:
    assert len(rules.duplicate_answers(map_group(("B", "B")))) == 1
    assert rules.duplicate_answers(map_group(("A", "B"))) == []
    matching = {
        "id": str(_uuid(50)),
        "type": "matching",
        "instructions": "Which feature does each cottage have? Choose A-C.",
        "word_limit": None,
        "options": [{"key": k, "text": f"Feature {k}"} for k in "ABC"],
        "n_correct": None,
        "image_key": None,
        "template": None,
        "questions": [
            _question(9, "matching", {"item": "Willow"}, "A"),
            _question(10, "matching", {"item": "Beech"}, "A"),
        ],
    }
    assert (
        len(
            rules.duplicate_answers(
                QuestionGroup.model_validate({**matching, "allow_reuse": False})
            )
        )
        == 1
    )
    assert (
        rules.duplicate_answers(QuestionGroup.model_validate({**matching, "allow_reuse": True}))
        == []
    )


@pytest.mark.parametrize(
    ("keys", "flagged"),
    [
        ("BBB", [4, 5, 6]),
        ("BBA", []),
        ("BBBA", [4, 5, 6]),
        ("BBAC", []),
        ("BBBAC", []),  # 60% is not over 60%
        ("BBBBA", [4, 5, 6, 7]),
        ("AB", []),
    ],
)
def test_rule_option_balance(keys: str, flagged: list[int]) -> None:
    groups = [mcq_group(4 + i, key) for i, key in enumerate(keys)]
    findings = rules.option_balance(groups)
    assert [_number(qid) for f in findings for qid in f.question_ids] == flagged
    if findings:
        assert findings[0].reason.code == RejectCode.OPTION_BALANCE
        assert "R-GEN-18" in findings[0].reason.detail


def test_validate_rejects_option_balance_across_mcq_groups() -> None:
    groups, result, _ = run(
        [keyed(mcq_group(n, "B")) for n in (4, 5, 6)], {n: answer(n, "B") for n in (4, 5, 6)}
    )
    assert result.passed is False
    assert [codes(groups, n) for n in (4, 5, 6)] == [["option_balance"]] * 3
    assert result.feedback == [
        "Questions 4, 5, 6 (mcq_single): option_balance: the key is B for 3 of the section's 3 "
        "single-answer MCQ questions (100%). Spread the correct letters (R-GEN-18, R-GEN-124)."
    ]


def _number(question_id: UUID) -> int:
    return int(str(question_id)[-3:]) - 100


def test_rule_solver_mismatch_uses_the_real_grader() -> None:
    group = form_group()
    question = group.questions[1]  # key "7"
    for response, mismatch in (("seven", False), ("7", False), ("eight", True)):
        grade = grade_question(question, group, TextAnswer(text=response))
        assert (rules.solver_mismatch(question, grade, response) is not None) is mismatch


# ---------------------------------------------------------------- feedback and metrics


def test_feedback_is_injected_by_question_generation_on_retry() -> None:
    bad = {
        **GOOD,
        3: answer(3, "Beech"),
        1: answer(1, "Okafor", ambiguous=True, why="two surnames"),
    }
    _, result, _ = run([keyed(form_group())], bad)

    injected = gq.validator_feedback_text(result.feedback)

    assert injected.splitlines() == [f"- {line}" for line in result.feedback]
    assert "ambiguous: the solver found it ambiguous: two surnames." in injected
    assert "Question 3 (form_completion, 'Cottage'): solver_mismatch" in injected


def test_metrics_report_the_reject_rate_per_reason(caplog: pytest.LogCaptureFixture) -> None:
    bad = {**GOOD, 3: answer(3, "Beech"), 4: answer(4, "B", ambiguous=True, why="both")}
    with caplog.at_level(logging.INFO):
        _, result, _ = run(
            [keyed(form_group({1: "Willow cottage"})), keyed(mcq_group(4, "B"))],
            {**bad, 1: answer(1, "Willow")},
        )

    metrics = result.metrics
    assert (metrics.questions, metrics.rejected, metrics.reject_rate) == (4, 3, 0.75)
    assert metrics.by_reason[RejectCode.SOLVER_MISMATCH] == 2  # Q1 key differs from "Willow"; Q3
    assert metrics.by_reason[RejectCode.ANSWER_VIOLATES_WORD_LIMIT] == 1
    assert metrics.by_reason[RejectCode.AMBIGUOUS] == 1
    assert metrics.reject_rate_by_reason[RejectCode.SOLVER_MISMATCH] == 0.5
    assert metrics.by_reason[RejectCode.OPTION_BALANCE] == 0
    assert set(metrics.by_reason) == set(RejectCode)
    record = next(r for r in caplog.records if r.name == vs.logger.name)
    assert "3 of 4 questions rejected (75%)" in record.getMessage()
    assert "solver_mismatch=50%" in record.getMessage()
    assert getattr(record, "validation_metrics")["rejected"] == 3  # noqa: B009


# ---------------------------------------------------------------- pipeline node


class _State(BaseModel):
    """The §9 GenerationState fields this node uses (GenerationState is not defined yet)."""

    transcript: Transcript | None = None
    groups: list[Any] = []
    validation: Any = None


def test_node_puts_the_section_result_in_state_validation() -> None:
    state = _State(transcript=TRANSCRIPT, groups=[keyed(form_group())])
    result = vs.validate_solver(state, llm=solver(GOOD), model="m")

    assert isinstance(result.validation, vs.SectionValidation)
    assert result.validation.passed is True
    assert all(q.status == "validated" for q in result.groups[0].group.questions)
    assert type(result.groups[0]).__name__ == "KeyedGroup"


def test_node_requires_a_transcript() -> None:
    with pytest.raises(ValueError, match="transcript"):
        vs.validate_solver(_State(groups=[keyed(form_group())]), llm=solver(GOOD), model="m")


def test_revalidating_a_fixed_group_clears_the_old_reasons() -> None:
    first, _, _ = run([keyed(form_group())], {**GOOD, 3: answer(3, "Beech")})
    again, result, _ = run(first, GOOD)
    assert result.passed is True
    assert report(again, 3)["reasons"] == [] and report(again, 3)["solver_answer"] == "willow"
