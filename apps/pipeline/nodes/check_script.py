"""Deterministic checks for generated Listening scripts."""

import math
import re
from collections.abc import Callable

from models import CheckReport, Script

_ALLOWED_SPEAKERS = {
    1: (2, 2),
    2: (1, 1),
    3: (2, 4),
    4: (1, 1),
}
_FORBIDDEN_MARKUP = (
    re.compile(r"\[[^\]]*\]|\([^)]*\)|\{[^}]*\}|<[^>]*>"),
    re.compile(r"(?m)^\s{0,3}(?:#{1,6}\s|[-*+]\s|>\s)"),
    re.compile(r"`{1,3}|\*{1,2}|_{1,2}"),
)
_WORD_PATTERN = re.compile(r"\w+(?:['\u2019]\w+)*")


def _words(text: str) -> list[str]:
    return _WORD_PATTERN.findall(text.casefold())


def _rounded_word_count(value: float) -> int:
    return math.floor(value + 0.5)


def _contains_word_sequence(haystack: list[str], needle: list[str]) -> bool:
    if not needle or len(needle) > len(haystack):
        return False
    return any(
        haystack[index : index + len(needle)] == needle
        for index in range(len(haystack) - len(needle) + 1)
    )


def check_script(script: Script, *, section_no: int, target_duration_s: float) -> CheckReport:
    """Return all deterministic script checks without raising for invalid script content."""
    if section_no not in _ALLOWED_SPEAKERS:
        raise ValueError("section_no must be between 1 and 4")
    if not math.isfinite(target_duration_s) or target_duration_s <= 0:
        raise ValueError("target_duration_s must be a finite positive number")

    expected_word_count = target_duration_s * 150 / 60
    min_word_count = _rounded_word_count(expected_word_count * 0.9)
    max_word_count = _rounded_word_count(expected_word_count * 1.1)
    spoken_words = [word for turn in script.turns for word in _words(turn.text)]
    used_speaker_ids = {turn.speaker_id for turn in script.turns}
    defined_speaker_ids = [speaker.id for speaker in script.speakers]
    speaker_count = len(used_speaker_ids)
    errors: list[str] = []

    if not script.turns:
        errors.append("Script must contain at least one turn.")
    for index, turn in enumerate(script.turns, start=1):
        if not turn.text.strip():
            errors.append(f"Turn {index} has empty text.")
        if any(pattern.search(turn.text) for pattern in _FORBIDDEN_MARKUP):
            errors.append(f"Turn {index} contains forbidden markup or a stage direction.")

    if not min_word_count <= len(spoken_words) <= max_word_count:
        errors.append(
            f"Word count {len(spoken_words)} is outside the allowed "
            f"{min_word_count}-{max_word_count} words."
        )

    min_speakers, max_speakers = _ALLOWED_SPEAKERS[section_no]
    if not min_speakers <= speaker_count <= max_speakers:
        expected = (
            str(min_speakers) if min_speakers == max_speakers else f"{min_speakers}-{max_speakers}"
        )
        errors.append(
            f"Section {section_no} requires {expected} distinct speaking IDs; found "
            f"{speaker_count}."
        )

    if len(defined_speaker_ids) != len(set(defined_speaker_ids)):
        errors.append("Speaker IDs must be unique.")
    if set(defined_speaker_ids) != used_speaker_ids:
        errors.append("Declared speakers must match the speakers used in turns.")

    for fact in script.planted_facts:
        fact_words = _words(fact.text)
        if not fact_words or not _contains_word_sequence(spoken_words, fact_words):
            errors.append(f"Planted fact does not appear in the script: {fact.text!r}.")

    return CheckReport(
        passed=not errors,
        errors=errors,
        word_count=len(spoken_words),
        expected_word_count=expected_word_count,
        min_word_count=min_word_count,
        max_word_count=max_word_count,
        speaker_count=speaker_count,
    )


def generate_script_with_retry(
    generate: Callable[[str], Script],
    *,
    section_no: int,
    target_duration_s: float,
) -> tuple[Script, CheckReport]:
    """Generate, check, and make at most one retry using checker feedback."""
    script = generate("")
    report = check_script(
        script,
        section_no=section_no,
        target_duration_s=target_duration_s,
    )
    if report.passed:
        return script, report

    feedback = "\n".join(f"- {error}" for error in report.errors)
    script = generate(feedback)
    return script, check_script(
        script,
        section_no=section_no,
        target_duration_s=target_duration_s,
    )
