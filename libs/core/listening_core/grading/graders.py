"""Deterministic question and attempt grading (MASTER_CONTEXT §6 and §8)."""

from collections.abc import Mapping, Sequence
from uuid import UUID

from listening_core.schemas.answers import ChoiceAnswer, TextAnswer
from listening_core.schemas.grading import GradeResult, ReasonCode
from listening_core.schemas.question_bank import (
    MATCHING_TYPES,
    MAX_QUESTION_NUMBER,
    Question,
    QuestionGroup,
    QuestionType,
    is_text_answer,
)

from .text_match import match_text

type Answer = ChoiceAnswer | TextAnswer


def grade_choice_answer(
    question: Question, group: QuestionGroup, response: ChoiceAnswer | None
) -> GradeResult:
    """Grade a single choice before applying group-wide selection rules."""
    if response is None or not response.choice.strip():
        return _result(question.id, ReasonCode.BLANK)

    key = response.choice.upper()
    if not any(option.key.upper() == key for option in group.options or ()):
        return _result(question.id, ReasonCode.INVALID_OPTION)

    eligible = group.questions if group.type == QuestionType.MCQ_MULTI else [question]
    if any(key == correct.upper() for slot in eligible for correct in slot.correct_keys()):
        return _result(question.id, ReasonCode.CORRECT, key)
    return _result(question.id, ReasonCode.WRONG)


def grade_question(
    question: Question, group: QuestionGroup, response: Answer | None
) -> GradeResult:
    """Grade a typed response, including a missing response."""
    if response is None:
        return _result(question.id, ReasonCode.BLANK)
    if is_text_answer(question.type):
        if not isinstance(response, TextAnswer):
            return _result(question.id, ReasonCode.WRONG)
        return match_text(
            response.text, question.accepted_answers, group.word_limit, question_id=question.id
        )
    if not isinstance(response, ChoiceAnswer):
        return _result(question.id, ReasonCode.INVALID_OPTION)
    return grade_choice_answer(question, group, response)


def grade_attempt(
    groups: Sequence[QuestionGroup], answers: Mapping[UUID, Answer | None]
) -> list[GradeResult]:
    """Return one grade per question in input order, ignoring unknown answer IDs."""
    grades: list[GradeResult] = []
    for group in groups:
        group_grades = [
            grade_question(question, group, answers.get(question.id))
            for question in group.questions
        ]
        if group.type == QuestionType.MCQ_MULTI and group.n_correct is not None:
            _limit_multi_select(group_grades, group.n_correct)
        elif not group.allow_reuse and (
            group.type in MATCHING_TYPES or group.type == QuestionType.SUMMARY_COMPLETION_BANK
        ):
            _limit_matching(group, answers, group_grades)
        grades.extend(group_grades)
    return grades


def _limit_multi_select(grades: list[GradeResult], cap: int) -> None:
    credited: set[str] = set()
    for index, grade in enumerate(grades):
        key = grade.matched_answer
        if key is None:
            continue
        if key in credited or len(credited) >= cap:
            grades[index] = _result(grade.question_id, ReasonCode.WRONG)
        else:
            credited.add(key)


def _limit_matching(
    group: QuestionGroup, answers: Mapping[UUID, Answer | None], grades: list[GradeResult]
) -> None:
    # Draft questions without a number follow numbered ones, in their supplied order.
    question_order = sorted(
        range(len(group.questions)),
        key=lambda index: group.questions[index].number or MAX_QUESTION_NUMBER + 1,
    )
    used: set[str] = set()
    for index in question_order:
        grade = grades[index]
        response = answers.get(grade.question_id)
        if not isinstance(response, ChoiceAnswer):
            continue
        if grade.reason_code not in (ReasonCode.CORRECT, ReasonCode.WRONG):
            continue

        key = response.choice.upper()
        if grade.is_correct and key in used:
            grades[index] = _result(grade.question_id, ReasonCode.WRONG)
        # A valid key is used even if it was the wrong answer for its first slot.
        used.add(key)


def _result(
    question_id: UUID, reason: ReasonCode, matched_answer: str | None = None
) -> GradeResult:
    return GradeResult(
        question_id=question_id,
        is_correct=reason == ReasonCode.CORRECT,
        reason_code=reason,
        matched_answer=matched_answer,
    )
