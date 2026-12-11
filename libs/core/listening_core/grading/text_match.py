"""Deterministic listening text grades following MASTER_CONTEXT §8."""

import json
from bisect import bisect_left
from collections.abc import Iterable, Sequence
from importlib.resources import files
from itertools import product
from uuid import UUID

from listening_core.schemas.grading import GradeResult, ReasonCode
from listening_core.schemas.question_bank import WordLimit

from .normalize import count_words, normalize
from .numbers import number_forms

_UK_TO_US: dict[str, str] = json.loads(
    files("listening_core").joinpath("grading", "uk_us.json").read_text(encoding="utf-8")
)
_US_TO_UK = {us: uk for uk, us in _UK_TO_US.items()}
_SPELLING_VARIANTS = _UK_TO_US | _US_TO_UK


def match_text(
    response: str,
    accepted: Sequence[str],
    word_limit: WordLimit | None,
    *,
    question_id: UUID,
) -> GradeResult:
    """Grade a response with the caller's question ID for the shared result schema."""
    normalized = normalize(response)
    reason = _classify(normalized, accepted, word_limit)
    return GradeResult(
        question_id=question_id,
        is_correct=reason == ReasonCode.CORRECT,
        reason_code=reason,
        matched_answer=normalized if reason == ReasonCode.CORRECT else None,
    )


def _classify(response: str, accepted: Sequence[str], word_limit: WordLimit | None) -> ReasonCode:
    if not response:
        return ReasonCode.BLANK
    if word_limit is not None and _exceeds_word_limit(response, word_limit):
        return ReasonCode.EXCEEDS_WORD_LIMIT

    answers = {form for answer in accepted for form in number_forms(normalize(answer)) if form}
    response_words = _spelling_key(response)
    answer_words = {_spelling_key(answer) for answer in answers}
    if response_words in answer_words:
        return ReasonCode.CORRECT
    if any(_plural_difference(response_words, words) for words in answer_words):
        return ReasonCode.PLURAL_MISMATCH
    if any(_is_near_miss(response, answer) for answer in answers):
        return ReasonCode.SPELLING_NEAR_MISS
    return ReasonCode.WRONG


def _exceeds_word_limit(response: str, limit: WordLimit) -> bool:
    count = count_words(response)
    if count <= limit.max_words:
        return False
    return not (
        limit.allow_number
        and count == limit.max_words + 1
        and any(word.isdecimal() for word in response.split())
    )


def _spelling_key(answer: str) -> tuple[str, ...]:
    return tuple(_US_TO_UK.get(word, word) for word in answer.split())


def _plural_difference(response: tuple[str, ...], answer: tuple[str, ...]) -> bool:
    if len(response) != len(answer):
        return False
    differences = [(a, b) for a, b in zip(response, answer, strict=True) if a != b]
    if len(differences) != 1:
        return False
    short, long = sorted(differences[0], key=len)
    return short.isalpha() and long in (f"{short}s", f"{short}es")


def _word_forms(word: str) -> tuple[str, ...]:
    variant = _SPELLING_VARIANTS.get(word)
    return (word,) if variant is None else (word, variant)


def _is_near_miss(response: str, answer: str) -> bool:
    if len(response) < 5:
        return False
    budget = 2 if len(response) >= 9 else 1
    for candidate in _spelling_forms(answer, response, budget):
        length = min(len(response), len(candidate))
        if length >= 5 and _within_distance(response, candidate, 2 if length >= 9 else 1):
            return True
    return False


def _spelling_forms(answer: str, response: str, budget: int) -> Iterable[str]:
    choices = [_word_forms(word) for word in answer.split()]
    if sum(len(forms) == 2 for forms in choices) <= 2:
        for words in product(*choices):
            yield " ".join(words)
        return

    reversed_response = response[::-1]
    if not any(
        _within_distance(spelling[::-1], reversed_response, budget, target_prefix=True)
        for spelling in choices[-1]
    ):
        return

    # Keep only prefixes that can still match a prefix of the response.
    # At a transposition crossing the boundary, deleting the remaining
    # source prefix costs no more than the transposition and its intervening edits.
    pending = [(0, "")]
    while pending:
        index, prefix = pending.pop()
        if index == len(choices):
            yield prefix
            continue
        offset = len(prefix) + bool(prefix)
        for spelling in sorted(choices[index], key=lambda word: response.startswith(word, offset)):
            candidate = f"{prefix} {spelling}" if prefix else spelling
            if response.startswith(candidate) or _within_distance(
                candidate, response, budget, target_prefix=True
            ):
                pending.append((index + 1, candidate))


def _within_distance(source: str, target: str, limit: int, *, target_prefix: bool = False) -> bool:
    """Compute true Damerau-Levenshtein distance within a small edit budget."""
    length_difference = len(source) - len(target)
    if length_difference > limit or (not target_prefix and length_difference < -limit):
        return False

    # Outside the band, length differences alone cost more than the edit budget.
    too_far = limit + 1
    rows = [{col: col for col in range(limit + 1)}]
    target_positions: dict[str, list[int]] = {}
    for col, char in enumerate(target, 1):
        target_positions.setdefault(char, []).append(col)
    last_source: dict[str, int] = {}

    for index, char in enumerate(source, 1):
        first = max(1, index - limit)
        last = min(len(target), index + limit)
        positions = target_positions.get(char, [])
        before_band = bisect_left(positions, first)
        last_match = positions[before_band - 1] if before_band else 0
        previous = rows[-1]
        row = {0: index} if index <= limit else {}

        for col in range(first, last + 1):
            other = target[col - 1]
            cost = int(char != other)
            distance = min(
                previous.get(col, too_far) + 1,
                row.get(col - 1, too_far) + 1,
                previous.get(col - 1, too_far) + cost,
            )
            # Transpositions can combine with insertions and deletions between the two letters.
            prior_index = last_source.get(other, 0)
            if prior_index and last_match:
                before_swap = rows[prior_index - 1].get(last_match - 1, too_far)
                distance = min(distance, before_swap + index - prior_index + col - last_match - 1)
            row[col] = distance
            if cost == 0:
                last_match = col

        rows.append(row)
        last_source[char] = index
    if target_prefix:
        return min(rows[-1].values(), default=too_far) <= limit
    return rows[-1].get(len(target), too_far) <= limit
