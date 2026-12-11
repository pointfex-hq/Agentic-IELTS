"""Golden score summaries using the shared Listening grading cases (§8)."""

import pytest

from app.services.scoring import ScoredSlot, summarize
from libs.core.tests.golden.test_golden_grading import GOLDEN_CASES, Case, build_attempt
from listening_core.grading import grade_attempt

_SCORE_CASES = [case for case in GOLDEN_CASES if case.score is not None]


@pytest.mark.parametrize("case", _SCORE_CASES, ids=lambda case: case.label)
def test_golden_scoring(case: Case) -> None:
    expected = case.score
    assert expected is not None, case.label

    groups, answers = build_attempt(case)
    grades = grade_attempt(groups, answers)
    questions = [question for group in groups for question in group.questions]
    assert [grade.question_id for grade in grades] == [question.id for question in questions]
    scores = summarize(
        [
            ScoredSlot(grade.question_id, section, question.type, grade.is_correct)
            for question, section, grade in zip(questions, expected.sections, grades, strict=True)
        ]
    )
    assert scores == expected.model_dump(exclude={"sections", "question_types"}), case.note
