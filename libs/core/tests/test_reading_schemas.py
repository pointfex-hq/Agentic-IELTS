"""Tests for the Reading schemas (R-02, MASTER_CONTEXT_READING §R2, §R5)."""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from listening_core.schemas.feedback import ErrorTag, Explanation
from listening_core.schemas.question_bank import (
    CHOICE_ANSWER_TYPES,
    LISTENING_TYPES,
    MATCHING_TYPES,
    READING_TYPES,
    TEXT_ANSWER_TYPES,
    Evidence,
    Question,
    QuestionGroup,
    QuestionType,
    TextEvidence,
)
from listening_core.schemas.reading import (
    Passage,
    PassagePublic,
    ReadingExplanation,
    ReadingSectionContent,
    ReadingTestContent,
)

FIXTURES = Path(__file__).parent / "fixtures"
VALID = sorted(FIXTURES.glob("valid_reading_*.json"))
INVALID = sorted(FIXTURES.glob("invalid_reading_*.json"))
NEW_TYPES = {
    "true_false_not_given",
    "yes_no_not_given",
    "matching_headings",
    "matching_information",
    "matching_features",
    "matching_sentence_endings",
    "summary_completion_bank",
    "diagram_label_completion",
}
SHARED_TYPES = {
    "mcq_single",
    "mcq_multi",
    "sentence_completion",
    "summary_completion",
    "note_completion",
    "table_completion",
    "flow_chart_completion",
    "short_answer",
}
RULES = {
    "tfng_options",
    "matching_headings_extra",
    "summary_bank_template",
    "choice_options_required",
    "labelling_image_key",
    "text_word_limit_required",
    "evidence_order",
    "reading_three_sections",
    "reading_section_numbers",
    "passage_section_match",
    "passage_exam_type_match",
    "paragraph_labels",
    "gt_text_counts",
    "evidence_kind",
    "unique_question_numbers",
}


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return data


def model_for(data: dict[str, Any]) -> type[BaseModel]:
    if "sections" in data:
        return ReadingTestContent
    if "passage" in data:
        return ReadingSectionContent
    return Passage if "texts" in data else QuestionGroup


def broken_rules(error: ValidationError) -> list[str]:
    """Messages raised by our own validators, without Pydantic's prefix."""
    return [str(e["ctx"]["error"]) for e in error.errors() if e["type"] == "value_error"]


# --------------------------------------------------------------------------- types


def test_reading_types_are_the_16_strings_of_r2() -> None:
    assert {t.value for t in READING_TYPES} == NEW_TYPES | SHARED_TYPES
    assert {t.value for t in READING_TYPES - LISTENING_TYPES} == NEW_TYPES
    assert set(QuestionType) == READING_TYPES | LISTENING_TYPES


def test_new_types_are_in_the_right_answer_family() -> None:
    assert {t.value for t in TEXT_ANSWER_TYPES} & NEW_TYPES == {"diagram_label_completion"}
    assert {t.value for t in CHOICE_ANSWER_TYPES} & NEW_TYPES == NEW_TYPES - {
        "diagram_label_completion"
    }
    assert {t.value for t in MATCHING_TYPES} == {
        "matching",
        "matching_headings",
        "matching_information",
        "matching_features",
        "matching_sentence_endings",
    }


# --------------------------------------------------------------------------- fixtures


def test_fixtures_cover_every_new_type_and_rule() -> None:
    assert {p.stem.removeprefix("valid_reading_") for p in VALID} >= NEW_TYPES
    assert {p.stem.removeprefix("invalid_reading_") for p in INVALID} == RULES


@pytest.mark.parametrize("path", VALID, ids=lambda p: p.stem)
def test_valid_fixture_parses_and_quotes_match_offsets(path: Path) -> None:
    data = load(path.stem)
    parsed = model_for(data).model_validate(data)
    assert model_for(data).model_validate_json(parsed.model_dump_json()) == parsed
    if isinstance(parsed, ReadingTestContent):
        for section in parsed.sections:
            text = {p.label: p.text for t in section.passage.texts for p in t.paragraphs}
            for question in (q for g in section.groups for q in g.questions):
                evidence = question.evidence
                assert isinstance(evidence, TextEvidence)
                span = text[evidence.paragraph][evidence.start_char : evidence.end_char]
                assert span == evidence.quote


@pytest.mark.parametrize("path", INVALID, ids=lambda p: p.stem)
def test_invalid_fixture_message_starts_with_its_rule_id(path: Path) -> None:
    data = load(path.stem)
    with pytest.raises(ValidationError) as caught:
        model_for(data).model_validate(data)
    messages = broken_rules(caught.value)
    assert messages
    rule = path.stem.removeprefix("invalid_reading_")
    assert all(message.startswith(f"[{rule}] ") for message in messages), messages


# --------------------------------------------------------------------------- evidence


def test_question_accepts_audio_or_text_evidence_but_not_a_mix() -> None:
    audio = load("valid_mcq_single")["questions"][0]
    text = load("valid_reading_true_false_not_given")["questions"][0]
    assert isinstance(Question.model_validate(audio).evidence, Evidence)
    assert isinstance(Question.model_validate(text).evidence, TextEvidence)
    for question in (audio, text):
        mixed = {**audio["evidence"], **text["evidence"]}
        with pytest.raises(ValidationError):
            Question.model_validate({**question, "evidence": mixed})


@pytest.mark.parametrize("change", [{"start_char": -1}, {"role": "proves"}, {"end_char": 0}])
def test_text_evidence_rejects_bad_values(change: dict[str, Any]) -> None:
    good = {"paragraph": "A", "start_char": 0, "end_char": 3, "quote": "abc", "role": "anchor"}
    TextEvidence.model_validate(good)
    with pytest.raises(ValidationError):
        TextEvidence.model_validate({**good, **change})


# --------------------------------------------------------------------------- rules


@pytest.mark.parametrize("kind", ["true_false_not_given", "yes_no_not_given"])
def test_not_given_types_reject_the_other_types_keys(kind: str) -> None:
    other = {"true_false_not_given": "yes_no_not_given"}.get(kind, "true_false_not_given")
    data = load(f"valid_reading_{kind}")
    data["options"] = load(f"valid_reading_{other}")["options"]
    data["questions"] = data["questions"][2:]  # NOT_GIVEN is valid in both
    with pytest.raises(ValidationError, match=r"\[tfng_options\]"):
        QuestionGroup.model_validate(data)


@pytest.mark.parametrize(
    ("exam_type", "section_no", "counts"),
    [
        ("academic", 1, {1}),
        ("academic", 2, {1}),
        ("academic", 3, {1}),
        ("general", 1, {2, 3}),
        ("general", 2, {2}),
        ("general", 3, {1}),
    ],
)
def test_text_counts_per_exam_type_and_section(
    exam_type: str, section_no: int, counts: set[int]
) -> None:
    accepted = set()
    for count in range(5):
        texts = [
            {"heading": None, "paragraphs": [{"label": "ABCDE"[k], "text": "Text."}]}
            for k in range(count)
        ]
        data = {
            **load("valid_reading_passage"),
            "exam_type": exam_type,
            "section_no": section_no,
            "texts": texts,
        }
        try:
            Passage.model_validate(data)
        except ValidationError as error:
            assert broken_rules(error)[0].startswith("[gt_text_counts] ")
        else:
            accepted.add(count)
    assert accepted == counts


@pytest.mark.parametrize("labels", ["", "B", "AC", "BA", "ab", "ABB"])
def test_paragraph_labels_must_be_consecutive(labels: str) -> None:
    data = load("valid_reading_passage")
    data.update(exam_type="academic")
    paragraphs = [{"label": label, "text": "Text."} for label in labels]
    data["texts"] = [{"heading": None, "paragraphs": paragraphs}]
    with pytest.raises(ValidationError, match=r"\[paragraph_labels\]"):
        Passage.model_validate(data)


# --------------------------------------------------------------------------- public and output


def test_passage_to_public_hides_topic_and_difficulty() -> None:
    passage = Passage.model_validate(load("valid_reading_passage"))
    public = passage.to_public()
    assert isinstance(public, PassagePublic)
    assert set(public.model_dump()) == {"id", "section_no", "title", "texts", "glossary"}
    assert public.texts == passage.texts


def test_reading_explanation_is_separate_from_the_listening_one() -> None:
    reading = {
        "why_wrong": "w",
        "where_in_passage": "paragraph B",
        "tip": "t",
        "error_tag": "tfng_confusion",
    }
    assert ReadingExplanation.model_validate(reading).error_tag is ErrorTag.TFNG_CONFUSION
    with pytest.raises(ValidationError):
        Explanation.model_validate(reading)
