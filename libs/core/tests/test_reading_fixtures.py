"""Validate the full Academic and General Training Reading fixtures (R-04)."""

import re
from pathlib import Path
from typing import Literal
from uuid import UUID

import pytest
from pydantic import BaseModel, TypeAdapter

from listening_core.grading import grade_attempt
from listening_core.grading.normalize import count_words
from listening_core.schemas.answers import ChoiceAnswer, TextAnswer
from listening_core.schemas.question_bank import (
    NOT_GIVEN_OPTION_KEYS,
    READING_TYPES,
    TEMPLATE_PLACEHOLDER,
    TextEvidence,
    is_text_answer,
)
from listening_core.schemas.reading import ExamType, ReadingTestContent

TEST_DIR = Path(__file__).parent
FIXTURES = TEST_DIR / "fixtures" / "reading"
EXAM_TYPES: tuple[ExamType, ...] = ("academic", "general")
R07_GOLDEN_CASES = TEST_DIR / "golden" / "reading_grading_cases.yaml"
EVIDENCE_ROLES = {
    "TRUE": "supports",
    "FALSE": "contradicts",
    "YES": "supports",
    "NO": "contradicts",
    "NOT_GIVEN": "anchor",
}

type Profile = Literal["all_correct", "score_27"]


class SampleAnswers(BaseModel):
    expected_raw: int
    answers: dict[UUID, ChoiceAnswer | TextAnswer]


@pytest.fixture(scope="module")
def reading_tests() -> dict[ExamType, ReadingTestContent]:
    return {
        exam_type: ReadingTestContent.model_validate_json(
            (FIXTURES / f"valid_{exam_type}_test.json").read_bytes()
        )
        for exam_type in EXAM_TYPES
    }


@pytest.fixture(scope="module")
def sample_answers() -> dict[ExamType, dict[Profile, SampleAnswers]]:
    adapter: TypeAdapter[dict[ExamType, dict[Profile, SampleAnswers]]] = TypeAdapter(
        dict[ExamType, dict[Profile, SampleAnswers]]
    )
    return adapter.validate_json((FIXTURES / "sample_answers.json").read_bytes())


@pytest.mark.parametrize(
    ("exam_type", "text_counts"), [("academic", (1, 1, 1)), ("general", (2, 2, 1))]
)
def test_fixture_structure(
    reading_tests: dict[ExamType, ReadingTestContent],
    exam_type: ExamType,
    text_counts: tuple[int, int, int],
) -> None:
    fixture = reading_tests[exam_type]
    assert fixture.exam_type == exam_type
    assert [section.section_no for section in fixture.sections] == [1, 2, 3]
    assert [len(section.passage.texts) for section in fixture.sections] == list(text_counts)

    numbers: list[int | None] = []
    for section, count in zip(fixture.sections, (13, 13, 14), strict=True):
        passage = section.passage
        paragraphs = [p for text in passage.texts for p in text.paragraphs]
        assert len(paragraphs) >= 3
        assert passage.word_count == sum(len(p.text.split()) for p in paragraphs)
        assert 150 <= passage.word_count <= 250
        if len(passage.texts) > 1:
            assert all(text.heading for text in passage.texts)

        questions = [question for group in section.groups for question in group.questions]
        assert len(questions) == count
        numbers.extend(question.number for question in questions)
    assert numbers == list(range(1, 41))


@pytest.mark.parametrize("exam_type", EXAM_TYPES)
def test_fixture_evidence(
    reading_tests: dict[ExamType, ReadingTestContent], exam_type: ExamType
) -> None:
    for section in reading_tests[exam_type].sections:
        paragraphs = {p.label: p.text for text in section.passage.texts for p in text.paragraphs}
        for group in section.groups:
            if group.template is not None:
                assert TEMPLATE_PLACEHOLDER.findall(group.template) == [
                    str(question.id) for question in group.questions
                ]
            for question in group.questions:
                evidence = question.evidence
                assert isinstance(evidence, TextEvidence)
                paragraph = paragraphs[evidence.paragraph]
                assert 0 <= evidence.start_char < evidence.end_char <= len(paragraph)
                assert paragraph[evidence.start_char : evidence.end_char] == evidence.quote, (
                    exam_type,
                    question.number,
                )
                if group.type in NOT_GIVEN_OPTION_KEYS:
                    assert evidence.role == EVIDENCE_ROLES[question.correct_keys()[0]]
                    if evidence.role == "anchor":
                        assert question.distractor_note
                else:
                    assert evidence.role == "supports"
                if is_text_answer(group.type):
                    assert group.word_limit is not None
                    for answer in question.accepted_answers:
                        assert answer.casefold() in evidence.quote.casefold()
                        assert count_words(answer) <= group.word_limit.max_words


@pytest.mark.parametrize("exam_type", EXAM_TYPES)
def test_gap_markup_matches_web_renderer(
    reading_tests: dict[ExamType, ReadingTestContent], exam_type: ExamType
) -> None:
    """The renderer adds its own input box and supports only level-two headings."""
    for section in reading_tests[exam_type].sections:
        for group in section.groups:
            for line in (group.template or "").splitlines():
                assert "__" not in line
                assert not line.startswith("#") or line.startswith("## ")
            for question in group.questions:
                assert not any("__" in str(value) for value in question.prompt.values())


@pytest.mark.parametrize("exam_type", EXAM_TYPES)
def test_answers_with_an_article_are_accepted(
    reading_tests: dict[ExamType, ReadingTestContent], exam_type: ExamType
) -> None:
    """Accept "the shelter" as well as "shelter" unless the gap already follows an article."""
    for section in reading_tests[exam_type].sections:
        for group in section.groups:
            if not is_text_answer(group.type):
                continue
            assert group.word_limit is not None
            for question in group.questions:
                before_gap = str(question.prompt["label"])
                if group.template is not None:
                    before_gap = group.template.split(f"{{{{Q:{question.id}}}}}")[0]
                if re.search(r"\b(a|an|the)\s*$", before_gap, re.IGNORECASE):
                    continue
                for answer in list(question.accepted_answers):
                    with_article = re.search(
                        rf"\b(a|an|the) {re.escape(answer)}\b",
                        question.evidence.quote,
                        re.IGNORECASE,
                    )
                    if with_article and count_words(with_article[0]) <= group.word_limit.max_words:
                        accepted = {value.casefold() for value in question.accepted_answers}
                        assert with_article[0].casefold() in accepted, question.number


def test_fixtures_cover_all_reading_types_and_have_distinct_ids(
    reading_tests: dict[ExamType, ReadingTestContent],
) -> None:
    sections = [section for fixture in reading_tests.values() for section in fixture.sections]
    groups = [group for section in sections for group in section.groups]
    assert {group.type for group in groups} == READING_TYPES
    ids = [section.passage.id for section in sections]
    ids.extend(group.id for group in groups)
    ids.extend(question.id for group in groups for question in group.questions)
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("exam_type", EXAM_TYPES)
@pytest.mark.parametrize(("profile", "score"), [("all_correct", 40), ("score_27", 27)])
def test_sample_answers_refer_to_fixture_slots(
    reading_tests: dict[ExamType, ReadingTestContent],
    sample_answers: dict[ExamType, dict[Profile, SampleAnswers]],
    exam_type: ExamType,
    profile: Profile,
    score: int,
) -> None:
    groups = [group for section in reading_tests[exam_type].sections for group in section.groups]
    sample = sample_answers[exam_type][profile]
    assert sample.expected_raw == score
    assert set(sample.answers) == {question.id for group in groups for question in group.questions}

    canonical_matches = 0
    for group in groups:
        option_keys = {option.key for option in group.options or []}
        for question in group.questions:
            answer = sample.answers[question.id]
            if is_text_answer(group.type):
                assert isinstance(answer, TextAnswer)
                canonical_matches += answer.text in question.accepted_answers
            else:
                assert isinstance(answer, ChoiceAnswer)
                assert not answer.choice or answer.choice in option_keys
                canonical_matches += answer.choice in question.correct_keys()
    assert canonical_matches == score


@pytest.mark.skipif(
    not R07_GOLDEN_CASES.is_file(),
    reason="Reading grader integration requires the R-07 Reading golden cases.",
)
@pytest.mark.parametrize("exam_type", EXAM_TYPES)
@pytest.mark.parametrize("profile", ["all_correct", "score_27"])
def test_sample_answers_grade_to_expected_raw_score(
    reading_tests: dict[ExamType, ReadingTestContent],
    sample_answers: dict[ExamType, dict[Profile, SampleAnswers]],
    exam_type: ExamType,
    profile: Profile,
) -> None:
    groups = [group for section in reading_tests[exam_type].sections for group in section.groups]
    sample = sample_answers[exam_type][profile]
    grades = grade_attempt(groups, sample.answers)
    assert len(grades) == 40
    assert sum(grade.is_correct for grade in grades) == sample.expected_raw
