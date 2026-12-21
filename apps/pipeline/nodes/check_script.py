"""Deterministic checks for generated Listening scripts."""

import logging
import math
import re
from collections.abc import Callable

from models import CheckReport, Script

logger = logging.getLogger(__name__)
MAX_SCRIPT_REWRITES = 3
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


def word_range(target_duration_s: float) -> tuple[int, int, int]:
    """Fewest, expected and most spoken words for a duration (§9: 150 a minute, +-10%)."""
    expected = target_duration_s * 150 / 60
    fewest, target, most = (_rounded_word_count(expected * share) for share in (0.9, 1.0, 1.1))
    return fewest, target, most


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
    min_word_count, _, max_word_count = word_range(target_duration_s)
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
    """Generate and check a script, then revise the best draft while it fails the checks.

    The best draft is returned even if it still fails, so ``check_script`` decides.
    """

    def draft(feedback: str) -> tuple[Script, CheckReport]:
        script = drop_unspoken_facts(generate(feedback))
        return script, check_script(
            script, section_no=section_no, target_duration_s=target_duration_s
        )

    best, report = draft("")
    for _ in range(MAX_SCRIPT_REWRITES):
        if report.passed:
            break
        logger.info("script rejected: %s", "; ".join(report.errors))
        revised, revised_report = draft(_rewrite_feedback(best, report))
        if _faults(revised_report) < _faults(report):
            best, report = revised, revised_report
    return best, report


def _faults(report: CheckReport) -> tuple[int, int]:
    """Order drafts: first by errors other than length, then by words outside the range."""
    too_short = max(0, report.min_word_count - report.word_count)
    too_long = max(0, report.word_count - report.max_word_count)
    off = too_short + too_long
    return len(report.errors) - (off > 0), off


def drop_unspoken_facts(script: Script) -> Script:
    """Remove planted facts the speakers never say word for word.

    Planted facts only label the script: questions are written from the transcript. A
    paraphrased label is no reason to pay for a whole new script.
    """
    spoken = [word for turn in script.turns for word in _words(turn.text)]
    kept = [
        fact for fact in script.planted_facts if _contains_word_sequence(spoken, _words(fact.text))
    ]
    if len(kept) < len(script.planted_facts):
        logger.info("dropped %d unspoken planted facts", len(script.planted_facts) - len(kept))
    return script.model_copy(update={"planted_facts": kept})


def _rewrite_feedback(script: Script, report: CheckReport) -> str:
    """The checker's errors, the rejected script, and how much to add or cut.

    Models judge length badly. Revising their own script gets much closer to the word count
    than writing a new one.
    """
    lines = ["Your previous script was rejected:", *(f"- {error}" for error in report.errors)]
    # Models add less than they are asked for, so aim for the top of the range.
    target = (
        report.max_word_count
        if report.word_count < report.min_word_count
        else (round(report.expected_word_count))
    )
    gap = target - report.word_count
    if report.word_count < report.min_word_count:
        turns = math.ceil(gap * len(script.turns) / max(report.word_count, 1))
        lines.append(
            f"Return the whole script again with at least {gap} more spoken words. Keep every "
            f"turn below and add about {turns} new turns of the same length in several places: "
            "more questions, explanations, examples, checks and small talk that fit the topic."
        )
    elif report.word_count > report.max_word_count:
        lines.append(f"Return the whole script again with about {-gap} fewer spoken words.")
    else:
        lines.append("Return the whole script again with these problems fixed and the same length.")
    lines.append("Previous script:")
    lines += [f"{turn.speaker_id}: {turn.text}" for turn in script.turns]
    return "\n".join(lines)
