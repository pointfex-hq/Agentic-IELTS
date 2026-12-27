"""Pure Reading section checks shared by generation and validation (§R2, §R8)."""

import re
from collections.abc import Iterable, Sequence
from string import ascii_uppercase
from unicodedata import normalize

from listening_core.grading.normalize import count_words
from listening_core.schemas.reading import GENERAL_TEXT_COUNTS, ExamType, PassageText

_GENERAL_RANGES = {1: (600, 800), 2: (650, 850), 3: (800, 1100)}
_MARKUP = re.compile(
    r"(?m)[*_\x60#|•●◦▪‣\u2043]|~~|\[[^\]]*\]|<[^>]+>|^\s*(?:[-+>]\s|\d+[.)]\s|---+|===+)"
)


def word_range(exam_type: ExamType, section_no: int) -> tuple[int, int]:
    return (700, 950) if exam_type == "academic" else _GENERAL_RANGES[section_no]


def _words(text: str) -> list[str]:
    normalized = normalize("NFKC", text).casefold().replace("\u2019", "'")
    return re.findall(r"[^\W_]+(?:'[^\W_]+)*", normalized)


def word_count(texts: Sequence[PassageText]) -> int:
    """Count paragraph bodies across texts, excluding headings and labels."""
    return sum(count_words(p.text) for text in texts for p in text.paragraphs)


def _windows(words: list[str], size: int) -> set[tuple[str, ...]]:
    return {tuple(words[i : i + size]) for i in range(len(words) - size + 1)}


def passage_errors(
    texts: Sequence[PassageText],
    *,
    exam_type: ExamType,
    section_no: int,
    forbidden_terms: Sequence[str],
    facts: Iterable[str],
) -> list[str]:
    errors: list[str] = []
    low, high = word_range(exam_type, section_no)
    count = word_count(texts)
    if not low <= count <= high:
        errors.append(f"[passage_words] expected {low}-{high} words, got {count}")
    allowed = (1,) if exam_type == "academic" else GENERAL_TEXT_COUNTS[section_no]
    if len(texts) not in allowed:
        errors.append(f"[gt_text_counts] expected one of {allowed} texts, got {len(texts)}")
    labels = [p.label for t in texts for p in t.paragraphs]
    if any(not t.paragraphs for t in texts) or labels != list(ascii_uppercase[: len(labels)]):
        errors.append("[paragraph_labels] use A, B, C ... across all texts without gaps or repeats")
    bodies: list[str] = []
    headings: list[str] = []
    for index, text in enumerate(texts, 1):
        if text.heading:
            headings.append(text.heading)
        if exam_type == "general" and len(texts) > 1 and not (text.heading or "").strip():
            errors.append(f"[gt_text_counts] missing heading for text {index}")
        bodies.extend(p.text for p in text.paragraphs)
    for part in (*headings, *bodies):
        for match in _MARKUP.finditer(part):
            errors.append(f"[markup] remove formatting or stage direction {match.group()!r}")
    # Include headings but never fabricate an eight-word match by joining unrelated headings.
    streams = [_words(" ".join(bodies)), *map(_words, headings)]
    for term in forbidden_terms:
        tokens = tuple(_words(term))
        if tokens and any(tokens in _windows(stream, len(tokens)) for stream in streams):
            errors.append(f"[forbidden_terms] remove {term!r}")
    sequences = {window for stream in streams for window in _windows(stream, 8)}
    for fact in facts:
        if sequences.intersection(_windows(_words(fact), 8)):
            errors.append(f"[no_verbatim_copy] paraphrase the copied wording from {fact!r}")
    return errors
