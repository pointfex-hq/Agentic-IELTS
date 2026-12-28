"""Golden score summaries: shared Listening cases (§8) and full Reading fixtures (§R7)."""

from pathlib import Path
from typing import Literal
from uuid import UUID

import pytest
from pydantic import BaseModel, TypeAdapter

from app.services.scoring import ScoredSlot, Scores, summarize
from libs.core.tests.golden.test_golden_grading import GOLDEN_CASES, Case, build_attempt
from listening_core.grading import grade_attempt
from listening_core.schemas.answers import ChoiceAnswer, TextAnswer
from listening_core.schemas.question_bank import QuestionType
from listening_core.schemas.reading import ExamType, ReadingTestContent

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


# --------------------------------------------------------------------------- R-08 Reading

_READING_FIXTURES = Path(__file__).parents[3] / "libs" / "core" / "tests" / "fixtures" / "reading"

type Profile = Literal["all_correct", "score_27"]


class SampleAnswers(BaseModel):
    expected_raw: int
    answers: dict[UUID, ChoiceAnswer | TextAnswer]


_SAMPLES = TypeAdapter(dict[ExamType, dict[Profile, SampleAnswers]])


def _reading_slots(exam_type: ExamType, profile: Profile = "score_27") -> list[ScoredSlot]:
    """Grade the stored sample answers of a full R-04 fixture with the real grader."""
    content = ReadingTestContent.model_validate_json(
        (_READING_FIXTURES / f"valid_{exam_type}_test.json").read_bytes()
    )
    samples = _SAMPLES.validate_json((_READING_FIXTURES / "sample_answers.json").read_bytes())
    groups = [group for section in content.sections for group in section.groups]
    grades = {
        grade.question_id: grade.is_correct
        for grade in grade_attempt(groups, samples[exam_type][profile].answers)
    }
    return [
        ScoredSlot(question.id, section.section_no, group.type, grades[question.id])
        for section in content.sections
        for group in section.groups
        for question in group.questions
    ]


def _with_raw(slots: list[ScoredSlot], raw: int) -> list[ScoredSlot]:
    return [
        ScoredSlot(slot.question_id, slot.section_no, slot.question_type, index < raw)
        for index, slot in enumerate(slots)
    ]


def _summarize_reading(slots: list[ScoredSlot], exam_type: ExamType) -> Scores:
    return summarize(slots, module="reading", exam_type=exam_type)


_READING_SCORE_27: list[tuple[ExamType, float, dict[QuestionType, tuple[int, int]]]] = [
    (
        "academic",
        6.5,
        {
            QuestionType.MATCHING_HEADINGS: (3, 2),
            QuestionType.TRUE_FALSE_NOT_GIVEN: (6, 4),
            QuestionType.SENTENCE_COMPLETION: (4, 2),
            QuestionType.MCQ_SINGLE: (3, 2),
            QuestionType.MCQ_MULTI: (2, 1),
            QuestionType.TABLE_COMPLETION: (4, 3),
            QuestionType.FLOW_CHART_COMPLETION: (4, 3),
            QuestionType.YES_NO_NOT_GIVEN: (6, 4),
            QuestionType.SUMMARY_COMPLETION_BANK: (5, 4),
            QuestionType.DIAGRAM_LABEL_COMPLETION: (3, 2),
        },
    ),
    (
        "general",
        5.5,
        {
            QuestionType.MATCHING_INFORMATION: (4, 2),
            QuestionType.MATCHING_FEATURES: (4, 3),
            QuestionType.SHORT_ANSWER: (5, 3),
            QuestionType.MATCHING_SENTENCE_ENDINGS: (4, 2),
            QuestionType.NOTE_COMPLETION: (5, 4),
            QuestionType.SUMMARY_COMPLETION: (4, 3),
            QuestionType.TRUE_FALSE_NOT_GIVEN: (6, 4),
            QuestionType.TABLE_COMPLETION: (4, 3),
            QuestionType.MCQ_SINGLE: (2, 2),
            QuestionType.SENTENCE_COMPLETION: (2, 1),
        },
    ),
]


@pytest.mark.parametrize(("exam_type", "band", "type_counts"), _READING_SCORE_27)
def test_reading_fixture_with_27_correct_uses_its_own_band_table(
    exam_type: ExamType, band: float, type_counts: dict[QuestionType, tuple[int, int]]
) -> None:
    assert _summarize_reading(_reading_slots(exam_type), exam_type) == {
        "raw_score": 27,
        "band_estimate": band,
        "label": "Estimated",
        "section_scores": {1: 8, 2: 9, 3: 10},
        "type_counts": type_counts,
    }


@pytest.mark.parametrize(("section_no", "raw"), [(1, 8), (2, 9), (3, 10)])
def test_reading_one_passage_practice_has_only_its_section_score(section_no: int, raw: int) -> None:
    slots = [slot for slot in _reading_slots("academic") if slot.section_no == section_no]
    scores = _summarize_reading(slots, "academic")
    assert scores["raw_score"] == raw
    assert scores["section_scores"] == {section_no: raw}
    assert sum(attempted for attempted, _ in scores["type_counts"].values()) == len(slots)
    assert scores["band_estimate"] is None
    assert scores["label"] == "Partial attempt: raw score only"


@pytest.mark.parametrize(
    ("exam_type", "raw", "band", "label"),
    [
        ("academic", 3, None, "Below Band 2.5 (no estimate)"),
        ("academic", 4, 2.5, "Estimated"),
        ("general", 8, None, "Below Band 3 (no estimate)"),
        ("general", 9, 3.0, "Estimated"),
    ],
)
def test_reading_full_attempt_around_the_lowest_band(
    exam_type: ExamType, raw: int, band: float | None, label: str
) -> None:
    scores = _summarize_reading(_with_raw(_reading_slots(exam_type), raw), exam_type)
    assert (scores["raw_score"], scores["band_estimate"], scores["label"]) == (raw, band, label)


@pytest.mark.parametrize("raw", [3, 27])
@pytest.mark.parametrize("exam_type", ["academic", "general"])
def test_reading_three_sections_with_39_questions_is_still_partial(
    exam_type: ExamType, raw: int
) -> None:
    slots = _with_raw(_reading_slots(exam_type)[:-1], raw)
    scores = _summarize_reading(slots, exam_type)
    assert len(slots) == 39 and set(scores["section_scores"]) == {1, 2, 3}
    assert scores["raw_score"] == raw
    assert scores["band_estimate"] is None
    assert scores["label"] == "Partial attempt: raw score only"
