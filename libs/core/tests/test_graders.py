from pathlib import Path
from timeit import repeat
from uuid import UUID, uuid4

import pytest

from listening_core.grading import grade_attempt, grade_choice_answer, grade_question
from listening_core.schemas.answers import ChoiceAnswer, TextAnswer
from listening_core.schemas.grading import ReasonCode
from listening_core.schemas.question_bank import (
    CHOICE_ANSWER_TYPES,
    LISTENING_TYPES,
    MATCHING_TYPES,
    READING_TYPES,
    TEXT_ANSWER_TYPES,
    QuestionGroup,
    QuestionType,
)
from listening_core.schemas.reading import ReadingTestContent

_FIXTURES = Path(__file__).with_name("fixtures")


def _group(kind: QuestionType) -> QuestionGroup:
    return QuestionGroup.model_validate_json(
        (_FIXTURES / f"valid_{kind}.json").read_text(encoding="utf-8")
    )


@pytest.mark.parametrize("kind", sorted(TEXT_ANSWER_TYPES & LISTENING_TYPES))
def test_text_question_types(kind: QuestionType) -> None:
    group = _group(kind)
    question = group.questions[0]
    expected = question.correct_keys()[0]
    cases = (
        (TextAnswer(text=f"  {expected.upper()}. "), ReasonCode.CORRECT),
        (TextAnswer(text="xyzzy"), ReasonCode.WRONG),
        (None, ReasonCode.BLANK),
        (TextAnswer(text=" .?! "), ReasonCode.BLANK),
        (ChoiceAnswer(choice="A"), ReasonCode.WRONG),
        (TextAnswer(text=" ".join(["word"] * 20)), ReasonCode.EXCEEDS_WORD_LIMIT),
    )
    for response, reason in cases:
        grade = grade_question(question, group, response)
        assert grade.question_id == question.id
        assert grade.reason_code == reason
        assert grade.is_correct is (reason == ReasonCode.CORRECT)


@pytest.mark.parametrize("kind", sorted(CHOICE_ANSWER_TYPES & LISTENING_TYPES))
def test_choice_question_types(kind: QuestionType) -> None:
    group = _group(kind)
    question = group.questions[0]
    correct = question.correct_keys()[0]
    keys = (
        {key for slot in group.questions for key in slot.correct_keys()}
        if kind == QuestionType.MCQ_MULTI
        else set(question.correct_keys())
    )
    assert group.options is not None
    wrong = next(option.key for option in group.options if option.key not in keys)
    cases = (
        (ChoiceAnswer(choice=correct.lower()), ReasonCode.CORRECT),
        (ChoiceAnswer(choice=wrong), ReasonCode.WRONG),
        (None, ReasonCode.BLANK),
        (ChoiceAnswer(choice=""), ReasonCode.BLANK),
        (ChoiceAnswer(choice=" \t"), ReasonCode.BLANK),
        (ChoiceAnswer(choice="NOT_AN_OPTION"), ReasonCode.INVALID_OPTION),
        (TextAnswer(text=correct), ReasonCode.INVALID_OPTION),
    )
    for response, reason in cases:
        grade = grade_question(question, group, response)
        assert grade.question_id == question.id
        assert grade.reason_code == reason
        assert grade.is_correct is (reason == ReasonCode.CORRECT)
        assert grade.matched_answer == (correct if grade.is_correct else None)


@pytest.mark.parametrize(
    ("keys", "reasons"),
    [
        (("b", "d"), (ReasonCode.CORRECT, ReasonCode.CORRECT)),
        (("D", "B"), (ReasonCode.CORRECT, ReasonCode.CORRECT)),
        (("B", "b"), (ReasonCode.CORRECT, ReasonCode.WRONG)),
        (("D", "D"), (ReasonCode.CORRECT, ReasonCode.WRONG)),
        (("B", "C"), (ReasonCode.CORRECT, ReasonCode.WRONG)),
        ((" ", "?"), (ReasonCode.BLANK, ReasonCode.INVALID_OPTION)),
    ],
)
def test_mcq_multi_scores_distinct_correct_letters(
    keys: tuple[str, str], reasons: tuple[ReasonCode, ReasonCode]
) -> None:
    group = _group(QuestionType.MCQ_MULTI)
    answers = {
        slot.id: ChoiceAnswer(choice=key) for slot, key in zip(group.questions, keys, strict=True)
    }
    grades = grade_attempt([group], answers)
    assert tuple(grade.reason_code for grade in grades) == reasons
    assert [grade.question_id for grade in grades] == [slot.id for slot in group.questions]
    assert sum(grade.is_correct for grade in grades) == reasons.count(ReasonCode.CORRECT)


def test_mcq_multi_uses_all_correct_keys_from_the_shared_schema() -> None:
    group = _group(QuestionType.MCQ_MULTI)
    b, d = group.questions
    group = group.model_copy(
        update={"questions": [b.model_copy(update={"correct_answer": ["A", "B"]}), d]}
    )
    result = grade_choice_answer(group.questions[0], group, ChoiceAnswer(choice="a"))
    assert result.is_correct and result.matched_answer == "A"
    grades = grade_attempt(
        [group], {b.id: ChoiceAnswer(choice="B"), d.id: ChoiceAnswer(choice="D")}
    )
    assert sum(grade.is_correct for grade in grades) == group.n_correct


@pytest.mark.parametrize(
    ("allow_reuse", "keys", "expected"),
    [
        (False, ("C", "A"), [ReasonCode.CORRECT, ReasonCode.CORRECT]),
        (False, ("C", "c"), [ReasonCode.CORRECT, ReasonCode.WRONG]),
        (False, ("a", "A"), [ReasonCode.WRONG, ReasonCode.WRONG]),
        (True, ("A", "A"), [ReasonCode.WRONG, ReasonCode.CORRECT]),
    ],
)
def test_matching_consumes_keys_in_question_number_order(
    allow_reuse: bool, keys: tuple[str, str], expected: list[ReasonCode]
) -> None:
    group = _group(QuestionType.MATCHING)
    first, second, _ = group.questions
    group = group.model_copy(update={"questions": [second, first], "allow_reuse": allow_reuse})
    answers = {first.id: ChoiceAnswer(choice=keys[0]), second.id: ChoiceAnswer(choice=keys[1])}
    grades = grade_attempt([group], answers)
    assert [grade.question_id for grade in grades] == [second.id, first.id]
    assert [grade.reason_code for grade in grades] == list(reversed(expected))


@pytest.mark.parametrize("allow_reuse", [False, True])
def test_matching_awards_only_the_first_correct_reuse_when_restricted(allow_reuse: bool) -> None:
    group = _group(QuestionType.MATCHING)
    first, second, _ = group.questions
    second = second.model_copy(update={"correct_answer": "C"})
    group = group.model_copy(update={"questions": [second, first], "allow_reuse": allow_reuse})
    answers = {first.id: ChoiceAnswer(choice="C"), second.id: ChoiceAnswer(choice="c")}
    grades = grade_attempt([group], answers)
    assert [grade.is_correct for grade in grades] == [allow_reuse, True]
    assert grades[0].reason_code == (ReasonCode.CORRECT if allow_reuse else ReasonCode.WRONG)


def test_matching_without_numbers_uses_input_order() -> None:
    group = _group(QuestionType.MATCHING)
    questions = [slot.model_copy(update={"number": None}) for slot in group.questions[:2]]
    group = group.model_copy(update={"questions": questions})
    answers = {slot.id: ChoiceAnswer(choice="A") for slot in questions}
    assert [grade.reason_code for grade in grade_attempt([group], answers)] == [
        ReasonCode.WRONG,
        ReasonCode.WRONG,
    ]


def test_attempt_keeps_group_order_and_ignores_unknown_answers() -> None:
    choice = _group(QuestionType.MCQ_SINGLE)
    text = _group(QuestionType.FORM_COMPLETION)
    first, second, _ = text.questions
    answers: dict[UUID, TextAnswer | ChoiceAnswer | None] = {
        uuid4(): ChoiceAnswer(choice="A"),
        choice.questions[0].id: ChoiceAnswer(choice="b"),
        first.id: TextAnswer(text="Pemberten"),
        second.id: None,
    }
    groups = [choice, text]
    grades = grade_attempt(groups, answers)
    assert [grade.question_id for grade in grades] == [
        slot.id for group in groups for slot in group.questions
    ]
    assert [grade.reason_code for grade in grades] == [
        ReasonCode.CORRECT,
        ReasonCode.SPELLING_NEAR_MISS,
        ReasonCode.BLANK,
        ReasonCode.BLANK,
    ]
    assert grade_attempt([], answers) == []


def test_forty_question_attempt_finishes_within_fifty_milliseconds() -> None:
    kinds = [
        *LISTENING_TYPES,
        QuestionType.FLOW_CHART_COMPLETION,
        QuestionType.FORM_COMPLETION,
        QuestionType.MAP_LABELLING,
        QuestionType.MATCHING,
        QuestionType.MCQ_SINGLE,
    ]
    groups: list[QuestionGroup] = []
    answers: dict[UUID, TextAnswer | ChoiceAnswer] = {}
    for kind in kinds:
        group = _group(kind)
        questions = [question.model_copy(update={"id": uuid4()}) for question in group.questions]
        groups.append(group.model_copy(update={"id": uuid4(), "questions": questions}))
        for question in questions:
            answer = question.correct_keys()[0]
            answers[question.id] = (
                TextAnswer(text=answer)
                if kind in TEXT_ANSWER_TYPES
                else ChoiceAnswer(choice=answer)
            )

    grades = grade_attempt(groups, answers)
    assert len(grades) == len(answers) == 40
    elapsed = min(repeat(lambda: grade_attempt(groups, answers), repeat=5, number=1))
    assert elapsed < 0.050, f"40 questions took {elapsed * 1000:.2f} ms"


@pytest.fixture(scope="module")
def reading_groups() -> dict[QuestionType, QuestionGroup]:
    groups: dict[QuestionType, QuestionGroup] = {}
    for exam in ("academic", "general"):
        path = _FIXTURES / "reading" / f"valid_{exam}_test.json"
        test = ReadingTestContent.model_validate_json(path.read_bytes())
        for section in test.sections:
            for group in section.groups:
                groups.setdefault(group.type, group)
    return groups


@pytest.mark.parametrize("kind", sorted(READING_TYPES & CHOICE_ANSWER_TYPES))
def test_reading_choice_keys(
    reading_groups: dict[QuestionType, QuestionGroup], kind: QuestionType
) -> None:
    group = reading_groups[kind]
    question = group.questions[0]
    key = question.correct_keys()[0]
    for response, reason in (
        (ChoiceAnswer(choice=key.swapcase()), ReasonCode.CORRECT),
        (ChoiceAnswer(choice="NOT_AN_OPTION"), ReasonCode.INVALID_OPTION),
        (ChoiceAnswer(choice=""), ReasonCode.BLANK),
        (None, ReasonCode.BLANK),
    ):
        grade = grade_question(question, group, response)
        assert grade == grade_choice_answer(question, group, response)
        assert grade.reason_code == reason


@pytest.mark.parametrize("kind", sorted(READING_TYPES & TEXT_ANSWER_TYPES))
def test_reading_text_uses_shared_matching(
    reading_groups: dict[QuestionType, QuestionGroup], kind: QuestionType
) -> None:
    group = reading_groups[kind]
    question = group.questions[0]
    response = TextAnswer(text=f"  {question.correct_keys()[0].upper()}. ")
    assert grade_question(question, group, response).reason_code == ReasonCode.CORRECT
    assert group.word_limit is not None
    excess = TextAnswer(text="word " * (group.word_limit.max_words + 1))
    assert grade_question(question, group, excess).reason_code == ReasonCode.EXCEEDS_WORD_LIMIT


@pytest.mark.parametrize(
    "kind", sorted((READING_TYPES & MATCHING_TYPES) | {QuestionType.SUMMARY_COMPLETION_BANK})
)
@pytest.mark.parametrize("allow_reuse", [False, True])
def test_reading_repeated_key_is_consumed_by_lowest_number(
    reading_groups: dict[QuestionType, QuestionGroup], kind: QuestionType, allow_reuse: bool
) -> None:
    group = reading_groups[kind]
    first, second = group.questions[:2]
    key = second.correct_keys()[0]
    assert key not in first.correct_keys()
    # The earlier question uses the key incorrectly, even though it appears second here.
    group = group.model_copy(
        update={"questions": [second, first, *group.questions[2:]], "allow_reuse": allow_reuse}
    )
    answers = {
        first.id: ChoiceAnswer(choice=key.lower()),
        second.id: ChoiceAnswer(choice=key.upper()),
    }
    grades = grade_attempt([group], answers)[:2]
    assert [grade.question_id for grade in grades] == [second.id, first.id]
    assert [grade.reason_code for grade in grades] == [
        ReasonCode.CORRECT if allow_reuse else ReasonCode.WRONG,
        ReasonCode.WRONG,
    ]
