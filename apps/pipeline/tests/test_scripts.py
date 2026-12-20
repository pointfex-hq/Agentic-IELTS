import json
from collections.abc import Sequence
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType

import pytest
from models import CheckReport, PlantedFact, Script, Speaker, Turn

from listening_core.llm.fake import FakeLLMClient
from listening_core.schemas.question_bank import QuestionType

PIPELINE_DIR = Path(__file__).resolve().parents[1]
_PLANTED_FACT = "The meeting starts at nine thirty."


def _load_node(name: str) -> ModuleType:
    spec = spec_from_file_location(name, PIPELINE_DIR / "nodes" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_check_script_module = _load_node("check_script")
_write_script_module = _load_node("write_script")
check_script = _check_script_module.check_script
MAX_SCRIPT_REWRITES = _check_script_module.MAX_SCRIPT_REWRITES
generate_script_with_retry = _check_script_module.generate_script_with_retry
render_script_prompt = _write_script_module.render_script_prompt
write_script = _write_script_module.write_script


def _script(
    *,
    word_count: int = 750,
    speaker_ids: Sequence[str] = ("Maya", "Elliot"),
    planted_facts: list[PlantedFact] | None = None,
) -> Script:
    words = _PLANTED_FACT.split()
    words.extend("spoken" for _ in range(word_count - len(words)))
    first_turn_words = words[:-1] if len(speaker_ids) > 1 else words
    turns = [Turn(speaker_id=speaker_ids[0], text=" ".join(first_turn_words))]
    if len(speaker_ids) > 1:
        turns.append(Turn(speaker_id=speaker_ids[1], text=words[-1]))
    return Script(
        turns=turns,
        speakers=[
            Speaker(id=speaker_id, accent="British English", gender="unspecified")
            for speaker_id in speaker_ids
        ],
        planted_facts=[
            PlantedFact(
                id="meeting_start",
                text=_PLANTED_FACT,
                question_type_hint=QuestionType.NOTE_COMPLETION,
            )
        ]
        if planted_facts is None
        else planted_facts,
    )


def test_check_script_accepts_valid_script() -> None:
    report = check_script(_script(), section_no=1, target_duration_s=300)

    assert report.passed
    assert report.errors == []
    assert report.word_count == 750
    assert (report.min_word_count, report.max_word_count) == (675, 825)
    assert report.speaker_count == 2


def test_check_script_rejects_too_short_script() -> None:
    report = check_script(_script(word_count=674), section_no=1, target_duration_s=300)

    assert not report.passed
    assert any("Word count" in error for error in report.errors)


def test_check_script_rejects_forbidden_markup() -> None:
    script = _script()
    script.turns[0].text = script.turns[0].text.replace(
        _PLANTED_FACT, f"[laughs] {_PLANTED_FACT}", 1
    )

    report = check_script(script, section_no=1, target_duration_s=300)

    assert not report.passed
    assert any("forbidden markup" in error for error in report.errors)


def test_check_script_rejects_empty_turn() -> None:
    script = _script()
    script.turns[0].text = ""

    report = check_script(script, section_no=1, target_duration_s=300)

    assert not report.passed
    assert any("Turn 1 has empty text" in error for error in report.errors)


def test_check_script_rejects_wrong_speaker_count() -> None:
    report = check_script(_script(speaker_ids=("Maya",)), section_no=1, target_duration_s=300)

    assert not report.passed
    assert any("requires 2 distinct speaking IDs" in error for error in report.errors)


def test_check_script_requires_each_planted_fact_in_the_script() -> None:
    script = _script(
        planted_facts=[
            PlantedFact(
                id="closing_time",
                text="The garden closes at sunset.",
                question_type_hint=QuestionType.NOTE_COMPLETION,
            )
        ]
    )

    report = check_script(script, section_no=1, target_duration_s=300)

    assert not report.passed
    assert any("Planted fact does not appear" in error for error in report.errors)


def test_render_script_prompt_includes_all_inputs_for_each_section() -> None:
    question_plan = [
        {"type": "note_completion", "count": 4},
        {"type": "map_labelling", "count": 6},
    ]
    section_distractor_rules = {
        1: "R-GEN-53",
        2: "R-GEN-153",
        3: "R-GEN-143",
        4: "R-GEN-93",
    }
    for section_no in range(1, 5):
        system, user, prompt_version = render_script_prompt(
            section_no=section_no,
            topic="community transport",
            accent_profile="British English",
            target_duration_s=300,
            question_plan=question_plan,
            retry_feedback="Make the route details clearer.",
        )

        assert "---" not in system
        assert "name: script_section" not in system
        assert prompt_version == 2
        assert "id, text, and" in system
        assert "question_type_hint" in system
        assert "natural distractor" in system
        assert "R-GEN-11" in system
        assert section_distractor_rules[section_no] in system
        assert f"Section number: {section_no}" in user
        assert "community transport" in user
        assert "British English" in user
        assert "300" in user
        assert "675 to 825, aim for 750" in user
        assert "note_completion" in user
        assert "map_labelling" in user
        plan_json = user.split("Question plan:\n", maxsplit=1)[1].split(
            "\n\nChecker feedback", maxsplit=1
        )[0]
        assert json.loads(plan_json) == question_plan
        assert "Make the route details clearer." in user
        assert "None means this is the first attempt" in user


def test_render_script_prompt_rejects_non_positive_duration() -> None:
    with pytest.raises(ValueError, match="target_duration_s"):
        render_script_prompt(
            section_no=1,
            topic="community transport",
            accent_profile="British English",
            target_duration_s=0,
            question_plan=[{"type": "map_labelling", "count": 1}],
        )


def test_write_script_uses_structured_client_and_script_temperature() -> None:
    fake = FakeLLMClient({"Script": _script()})

    script, prompt_version = write_script(
        fake,
        section_no=1,
        topic="community transport",
        accent_profile="British English",
        target_duration_s=300,
        question_plan=[{"type": "form_completion", "count": 5}],
        model="test-model",
    )

    assert isinstance(script, Script)
    assert prompt_version == 2
    assert fake.last_call.schema_name == "Script"
    assert fake.last_call.model == "test-model"
    assert fake.last_call.temperature == 0.8
    assert "form_completion" in fake.last_call.user
    assert "None." in fake.last_call.user


def test_write_script_retries_once_with_checker_feedback() -> None:
    fake = FakeLLMClient(
        {"Script": lambda call: _script(word_count=674) if len(fake.calls) == 1 else _script()}
    )

    def generate(retry_feedback: str) -> Script:
        script, _ = write_script(
            fake,
            section_no=1,
            topic="community transport",
            accent_profile="British English",
            target_duration_s=300,
            question_plan=[{"type": "form_completion", "count": 5}],
            model="test-model",
            retry_feedback=retry_feedback,
        )
        return Script.model_validate(script)

    script, report = generate_script_with_retry(generate, section_no=1, target_duration_s=300)

    assert report.passed
    assert isinstance(script, Script)
    assert len(fake.calls) == 2
    assert "Word count" in fake.last_call.user


def _rewrites(*scripts: Script) -> tuple[Script, CheckReport, list[str]]:
    drafts = iter(scripts)
    feedback: list[str] = []

    def generate(retry_feedback: str) -> Script:
        feedback.append(retry_feedback)
        return next(drafts)

    script, report = generate_script_with_retry(generate, section_no=1, target_duration_s=300)
    return script, report, feedback


def test_a_rewrite_sees_the_rejected_script_and_the_missing_words() -> None:
    short = _script(word_count=500)
    _, report, feedback = _rewrites(short, _script())

    assert report.passed
    assert feedback[0] == ""
    assert "at least 325 more spoken words" in feedback[1]
    assert f"{short.turns[0].speaker_id}: {short.turns[0].text}" in feedback[1]


def test_rewrites_keep_the_best_draft_and_stop_at_the_limit() -> None:
    _, report, feedback = _rewrites(
        _script(word_count=300),
        _script(word_count=650),
        _script(word_count=400),
        _script(word_count=500),
    )

    assert len(feedback) == 1 + MAX_SCRIPT_REWRITES
    assert not report.passed
    assert report.word_count == 650
    assert "Word count 650" in feedback[3]  # the worse third draft is not built on


def test_unspoken_planted_facts_are_dropped() -> None:
    script = _script()
    fact = script.planted_facts[0].model_copy(update={"id": "extra", "text": "never said aloud"})
    planted = script.model_copy(update={"planted_facts": [*script.planted_facts, fact]})

    kept, report, feedback = _rewrites(planted)

    assert report.passed and len(feedback) == 1
    assert kept.planted_facts == script.planted_facts


def test_curly_punctuation_in_a_script_becomes_typable() -> None:
    assert Turn(speaker_id="Mia", text="It\u2019s free Wi\u2011Fi").text == "It's free Wi-Fi"
