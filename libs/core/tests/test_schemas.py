"""Tests for the shared schemas (L-02, MASTER_CONTEXT §4, §6)."""

import copy
import json
import subprocess
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from listening_core.schemas.answers import ChoiceAnswer, TextAnswer
from listening_core.schemas.feedback import ErrorTag, Explanation
from listening_core.schemas.grading import GradeResult, ReasonCode
from listening_core.schemas.question_bank import (
    CHOICE_ANSWER_TYPES,
    LISTENING_TYPES,
    TEXT_ANSWER_TYPES,
    GroupPublic,
    QuestionGroup,
    QuestionPublic,
    QuestionType,
    SectionContent,
    TestContent,
)
from listening_core.schemas.transcript import Transcript

FIXTURES = Path(__file__).parent / "fixtures"
REPO_ROOT = Path(__file__).resolve().parents[3]
FORBIDDEN_PUBLIC_KEYS = {
    "correct_answer",
    "accepted_answers",
    "evidence",
    "distractor_note",
    "difficulty",
}
# Reading fixtures (valid_reading_*, invalid_reading_*) are tested in test_reading_schemas.py.
VALID_FIXTURES = sorted(set(FIXTURES.glob("valid_*")) - set(FIXTURES.glob("valid_reading_*")))
INVALID_FIXTURES = sorted(set(FIXTURES.glob("invalid_*")) - set(FIXTURES.glob("invalid_reading_*")))


def load(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text())
    return data


def load_valid(question_type: str) -> dict[str, Any]:
    return load(FIXTURES / f"valid_{question_type}.json")


def all_keys(value: object) -> set[str]:
    """Every dict key at any depth of a JSON-like value."""
    if isinstance(value, dict):
        keys = set(value)
        for child in value.values():
            keys |= all_keys(child)
        return keys
    if isinstance(value, list):
        return set().union(*(all_keys(v) for v in value)) if value else set()
    return set()


def assert_rule(data: dict[str, Any], rule: str) -> None:
    with pytest.raises(ValidationError, match=rf"\[{rule}\]"):
        QuestionGroup.model_validate(data)


# --------------------------------------------------------------------------- enums


def test_listening_types_are_the_13_strings_from_section_4() -> None:
    assert {t.value for t in LISTENING_TYPES} == {
        "form_completion",
        "note_completion",
        "table_completion",
        "flow_chart_completion",
        "summary_completion",
        "sentence_completion",
        "short_answer",
        "mcq_single",
        "mcq_multi",
        "matching",
        "map_labelling",
        "plan_labelling",
        "diagram_labelling",
    }


def test_question_type_families_partition_all_types() -> None:
    assert len(TEXT_ANSWER_TYPES & LISTENING_TYPES) == 7
    assert TEXT_ANSWER_TYPES.isdisjoint(CHOICE_ANSWER_TYPES)
    assert set(QuestionType) == TEXT_ANSWER_TYPES | CHOICE_ANSWER_TYPES


def test_reason_code_and_error_tag_values_match_section_6() -> None:
    assert {r.value for r in ReasonCode} == {
        "correct",
        "blank",
        "wrong",
        "spelling_near_miss",
        "plural_mismatch",
        "exceeds_word_limit",
        "invalid_option",
    }
    assert {t.value for t in ErrorTag} == {
        "spelling",
        "plural",
        "word_limit",
        "number_confusion",
        "blank",
        "distractor_trap",
        "paraphrase_miss",
        "missed_signpost",
        "tfng_confusion",
        "main_idea_miss",
        "other",
    }


# --------------------------------------------------------------------------- fixtures


def test_fixtures_cover_every_question_type_and_eight_invalid_rules() -> None:
    covered = {p.stem.removeprefix("valid_") for p in VALID_FIXTURES}
    assert covered == {t.value for t in LISTENING_TYPES}
    assert len(INVALID_FIXTURES) == 8


@pytest.mark.parametrize("path", VALID_FIXTURES, ids=lambda p: p.stem)
def test_question_group_valid_fixture_parses(path: Path) -> None:
    group = QuestionGroup.model_validate(load(path))
    assert group.type.value == path.stem.removeprefix("valid_")
    assert group.questions


@pytest.mark.parametrize("path", INVALID_FIXTURES, ids=lambda p: p.stem)
def test_question_group_invalid_fixture_names_broken_rule(path: Path) -> None:
    assert_rule(load(path), path.stem.removeprefix("invalid_"))


# --------------------------------------------------------------------------- validators


def test_question_number_outside_1_to_40_is_rejected() -> None:
    data = load_valid("short_answer")
    data["questions"][0]["number"] = 41
    with pytest.raises(ValidationError, match="less than or equal to 40"):
        QuestionGroup.model_validate(data)


def test_question_number_none_is_allowed_before_assembly() -> None:
    data = load_valid("short_answer")
    for q in data["questions"]:
        q["number"] = None
    QuestionGroup.model_validate(data)


def test_question_group_duplicate_numbers_rejected() -> None:
    data = load_valid("matching")
    data["questions"][1]["number"] = data["questions"][0]["number"]
    assert_rule(data, "unique_question_numbers")


def _section(section_no: int, *groups: dict[str, Any]) -> dict[str, Any]:
    return {"section_no": section_no, "instructions": "Listen and answer.", "groups": list(groups)}


def test_test_content_duplicate_numbers_across_sections_rejected() -> None:
    # short_answer uses 39-40; renumber diagram_labelling (33-34) to clash with it.
    clash = load_valid("diagram_labelling")
    clash["questions"][0]["number"] = 39
    data = {
        "title": "Practice Test 1",
        "sections": [_section(3, clash), _section(4, load_valid("short_answer"))],
    }
    with pytest.raises(ValidationError, match=r"\[unique_question_numbers\].*39"):
        TestContent.model_validate(data)


def test_test_content_duplicate_numbers_within_section_rejected() -> None:
    data = _section(1, load_valid("form_completion"), load_valid("form_completion"))
    copy_group = data["groups"][1]
    copy_group["id"] = str(uuid4())
    copy_group["template"] = None  # its placeholders point at the original question ids
    for q in copy_group["questions"]:
        q["id"] = str(uuid4())
    with pytest.raises(ValidationError, match=r"\[unique_question_numbers\]"):
        SectionContent.model_validate(data)


def test_test_content_valid_parses() -> None:
    test = TestContent.model_validate(
        {
            "title": "Practice Test 1",
            "sections": [
                _section(1, load_valid("form_completion"), load_valid("table_completion")),
                _section(2, load_valid("map_labelling"), load_valid("mcq_multi")),
                _section(3, load_valid("mcq_single"), load_valid("sentence_completion")),
                _section(4, load_valid("flow_chart_completion"), load_valid("short_answer")),
            ],
        }
    )
    assert [s.section_no for s in test.sections] == [1, 2, 3, 4]


def test_test_content_duplicate_section_numbers_rejected() -> None:
    data = {
        "title": "Practice Test 1",
        "sections": [_section(1, load_valid("form_completion")), _section(1)],
    }
    with pytest.raises(ValidationError, match=r"\[unique_section_numbers\]"):
        TestContent.model_validate(data)


def test_evidence_end_before_start_rejected() -> None:
    data = load_valid("form_completion")
    data["questions"][0]["evidence"]["end_s"] = data["questions"][0]["evidence"]["start_s"] - 1
    assert_rule(data, "evidence_order")


def test_text_question_list_correct_answer_rejected() -> None:
    data = load_valid("short_answer")
    data["questions"][0]["correct_answer"] = ["animal skins"]
    assert_rule(data, "text_correct_answer")


def test_choice_question_with_accepted_answers_rejected() -> None:
    data = load_valid("mcq_single")
    data["questions"][0]["accepted_answers"] = ["B"]
    assert_rule(data, "choice_no_accepted_answers")


def test_choice_question_list_of_valid_keys_accepted() -> None:
    data = load_valid("mcq_single")
    data["questions"][0]["correct_answer"] = ["B"]
    QuestionGroup.model_validate(data)


def test_choice_empty_options_rejected() -> None:
    data = load_valid("matching")
    data["options"] = []
    assert_rule(data, "choice_options_required")


def test_choice_duplicate_option_keys_rejected() -> None:
    data = load_valid("matching")
    data["options"][1]["key"] = "A"
    assert_rule(data, "option_keys_unique")


def test_mcq_multi_n_correct_below_two_rejected() -> None:
    data = load_valid("mcq_multi")
    data["n_correct"] = 1
    data["questions"] = data["questions"][:1]
    assert_rule(data, "mcq_multi_n_correct")


def test_mcq_multi_missing_n_correct_rejected() -> None:
    data = load_valid("mcq_multi")
    data["n_correct"] = None
    assert_rule(data, "mcq_multi_n_correct")


def test_mcq_multi_repeated_correct_option_rejected() -> None:
    data = load_valid("mcq_multi")
    data["questions"][1]["correct_answer"] = data["questions"][0]["correct_answer"]
    assert_rule(data, "mcq_multi_distinct_answers")


@pytest.mark.parametrize("question_type", ["plan_labelling", "diagram_labelling"])
def test_labelling_empty_image_key_rejected(question_type: str) -> None:
    data = load_valid(question_type)
    data["image_key"] = ""
    assert_rule(data, "labelling_image_key")


def test_template_placeholder_not_a_uuid_rejected() -> None:
    data = load_valid("note_completion")
    data["template"] += "\n- Extra: {{Q:eleven}}"
    assert_rule(data, "template_placeholder_ref")


def test_question_type_must_match_group_type() -> None:
    data = load_valid("note_completion")
    data["questions"][0]["type"] = "form_completion"
    assert_rule(data, "question_type_matches_group")


def test_unknown_field_rejected() -> None:
    data = load_valid("mcq_single")
    data["questions"][0]["explanation"] = "not in §6"
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        QuestionGroup.model_validate(data)


def test_difficulty_outside_1_to_5_rejected() -> None:
    data = load_valid("mcq_single")
    data["questions"][0]["difficulty"] = 6
    with pytest.raises(ValidationError, match="less than or equal to 5"):
        QuestionGroup.model_validate(data)


# --------------------------------------------------------------------------- public projection


@pytest.mark.parametrize("path", VALID_FIXTURES, ids=lambda p: p.stem)
def test_group_to_public_never_contains_forbidden_keys(path: Path) -> None:
    public = QuestionGroup.model_validate(load(path)).to_public()
    assert isinstance(public, GroupPublic)
    dumped = public.model_dump(mode="json")
    assert all_keys(dumped).isdisjoint(FORBIDDEN_PUBLIC_KEYS)
    assert all_keys(json.loads(public.model_dump_json())).isdisjoint(FORBIDDEN_PUBLIC_KEYS)


def test_question_public_serialization_has_no_forbidden_keys() -> None:
    group = QuestionGroup.model_validate(load_valid("form_completion"))
    for question in group.questions:
        public = question.to_public()
        assert isinstance(public, QuestionPublic)
        assert all_keys(public.model_dump(mode="json")).isdisjoint(FORBIDDEN_PUBLIC_KEYS)
        assert public.id == question.id and public.prompt == question.prompt


@pytest.mark.parametrize("model", [QuestionPublic, GroupPublic], ids=lambda m: m.__name__)
def test_public_json_schema_has_no_forbidden_properties(model: type[QuestionPublic]) -> None:
    schema = model.model_json_schema()
    properties: set[str] = set()
    for definition in [schema, *schema.get("$defs", {}).values()]:
        properties |= set(definition.get("properties", {}))
    assert properties.isdisjoint(FORBIDDEN_PUBLIC_KEYS)


def test_public_models_reject_forbidden_fields() -> None:
    question = load_valid("form_completion")["questions"][0]
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        QuestionPublic.model_validate(question)


def test_to_public_does_not_mutate_source_group() -> None:
    data = load_valid("matching")
    group = QuestionGroup.model_validate(copy.deepcopy(data))
    group.to_public()
    assert group.model_dump(mode="json") == QuestionGroup.model_validate(data).model_dump(
        mode="json"
    )


# --------------------------------------------------------------------------- other schemas


def test_text_answer_max_200_chars() -> None:
    assert TextAnswer(text="Greenwood").text == "Greenwood"
    TextAnswer(text="x" * 200)
    with pytest.raises(ValidationError):
        TextAnswer(text="x" * 201)


def test_answer_payloads_reject_the_other_shape() -> None:
    assert ChoiceAnswer.model_validate({"choice": "C"}).choice == "C"
    with pytest.raises(ValidationError):
        ChoiceAnswer.model_validate({"text": "C"})
    with pytest.raises(ValidationError):
        TextAnswer.model_validate({"choice": "C"})


def test_grade_result_parses() -> None:
    result = GradeResult.model_validate(
        {
            "question_id": str(uuid4()),
            "is_correct": False,
            "reason_code": "spelling_near_miss",
            "matched_answer": None,
        }
    )
    assert result.reason_code is ReasonCode.SPELLING_NEAR_MISS


def test_transcript_parses_segments_and_words() -> None:
    transcript = Transcript.model_validate(
        {
            "audio_id": str(uuid4()),
            "source": "script_aligned",
            "segments": [
                {
                    "start_s": 12.4,
                    "end_s": 14.0,
                    "speaker": "receptionist",
                    "text": "Good morning.",
                    "words": [
                        {"w": "Good", "start_s": 12.4, "end_s": 12.9},
                        {"w": "morning.", "start_s": 12.9, "end_s": 14.0},
                    ],
                }
            ],
        }
    )
    assert transcript.segments[0].words[1].w == "morning."


def test_transcript_unknown_source_rejected() -> None:
    with pytest.raises(ValidationError):
        Transcript.model_validate({"audio_id": str(uuid4()), "source": "manual", "segments": []})


def test_explanation_rejects_unknown_error_tag() -> None:
    base = {"why_wrong": "w", "where_in_audio": "at 1:02", "tip": "t"}
    assert (
        Explanation.model_validate({**base, "error_tag": "spelling"}).error_tag is ErrorTag.SPELLING
    )
    with pytest.raises(ValidationError):
        Explanation.model_validate({**base, "error_tag": "careless"})


# --------------------------------------------------------------------------- generated files


def test_docs_schemas_are_current() -> None:
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "export_schemas.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
