"""Put ASR word timings onto a text whose exact words are known (L-09).

``align_words`` matches the known words with the recognised ones by sequence alignment. Every
known word gets a time: a matched word gets the time it was heard, a misheard word shares the
time of what was heard instead, and a word the ASR missed is spread over the gap between its
neighbours. Coverage is the share of known words that were really matched.
"""

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from uuid import UUID

from listening_core.grading.numbers import words_to_int
from listening_core.schemas.transcript import Segment, Transcript, Word
from listening_core.transcripts import ScriptLike

logger = logging.getLogger(__name__)
MIN_COVERAGE = 0.95

# Dates: a script says "the fourteenth", ASR writes "14th".
_WRITTEN_ORDINAL = re.compile(r"(\d+)(?:st|nd|rd|th)")
_ORDINALS = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7,
    "eighth": 8, "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12, "thirteenth": 13,
    "fourteenth": 14, "fifteenth": 15, "sixteenth": 16, "seventeenth": 17, "eighteenth": 18,
    "nineteenth": 19, "twentieth": 20, "thirtieth": 30,
}  # fmt: skip


@dataclass(frozen=True)
class _Token:
    """The comparable part of one word: "G-R-E" gives g, r and e."""

    key: str
    start_s: float
    end_s: float


@dataclass(frozen=True)
class Alignment:
    words: list[list[Word]]  # the known words of each text, timed
    coverage: float  # 0..1


def _number(word: str) -> int | None:
    """15 for "fifteen", "fifteenth" and "15th"; None for other words."""
    if written := _WRITTEN_ORDINAL.fullmatch(word):
        return int(written.group(1))
    tens, _, ones = word.rpartition("-")
    ordinal = _ORDINALS.get(ones)
    if ordinal is None:
        return words_to_int(word)
    if not tens:
        return ordinal
    start = words_to_int(tens)
    return start + ordinal if start is not None and start % 10 == 0 else None


def _keys(word: str) -> list[str]:
    """Lower case without punctuation. A number word becomes digits, as ASR often writes it."""
    number = _number(word.casefold().strip(".,;:!?\"'()"))
    if number is not None:
        return [str(number)]
    folded = word.casefold().replace("'", "").replace("\u2019", "")
    parts = "".join(char if char.isalnum() else " " for char in folded).split()
    numbers = [_number(part) for part in parts]
    return [
        part if value is None else str(value) for part, value in zip(parts, numbers, strict=True)
    ]


def _spread(weights: Sequence[int], start_s: float, end_s: float) -> list[tuple[float, float]]:
    """Divide a time span between items in proportion to their length."""
    total = sum(weights)
    spans = []
    done = 0
    for weight in weights:
        first = start_s + (end_s - start_s) * done / total
        done += weight
        spans.append((first, start_s + (end_s - start_s) * done / total))
    return spans


def _heard_tokens(heard: Sequence[Word]) -> list[_Token]:
    tokens = []
    for word in heard:
        keys = _keys(word.w)
        spans = _spread([len(key) for key in keys], word.start_s, word.end_s)
        tokens += [_Token(key, *span) for key, span in zip(keys, spans, strict=True)]
    return tokens


def _token_times(
    known: Sequence[str], heard: Sequence[_Token]
) -> tuple[list[tuple[float, float]], int]:
    """A time span for every known token, and how many of them were matched."""
    times: list[tuple[float, float] | None] = [None] * len(known)
    matched = 0
    matcher = SequenceMatcher(None, known, [token.key for token in heard], autojunk=False)
    for tag, a1, a2, b1, b2 in matcher.get_opcodes():
        if tag == "equal":
            times[a1:a2] = [(token.start_s, token.end_s) for token in heard[b1:b2]]
            matched += a2 - a1
        elif tag == "replace":
            said = "".join(known[a1:a2])
            recognised = "".join(token.key for token in heard[b1:b2])
            if len(said) > 2 * len(recognised):
                continue  # mostly missed, not misheard: _fill_gaps uses the whole gap
            times[a1:a2] = _spread(
                [len(key) for key in known[a1:a2]], heard[b1].start_s, heard[b2 - 1].end_s
            )
            if said == recognised:  # split differently: "G-R-E-E-N" and "green"
                matched += a2 - a1
    return _fill_gaps(known, times), matched


def _fill_gaps(
    known: Sequence[str], times: Sequence[tuple[float, float] | None]
) -> list[tuple[float, float]]:
    """Spread unheard words between their neighbours. At an edge they get the edge's time."""
    filled: list[tuple[float, float]] = []
    index = 0
    while index < len(times):
        span = times[index]
        if span is not None:
            filled.append(span)
            index += 1
            continue
        stop = index
        while stop < len(times) and times[stop] is None:
            stop += 1
        after = times[stop] if stop < len(times) else None
        start_s = filled[-1][1] if filled else (after[0] if after else 0.0)
        end_s = max(start_s, after[0]) if after else start_s
        filled += _spread([len(key) for key in known[index:stop]], start_s, end_s)
        index = stop
    return filled


def align_words(texts: Sequence[str], heard: Sequence[Word]) -> Alignment:
    """Time every word of ``texts`` from the recognised words, both in spoken order."""
    owners: list[tuple[int, str]] = []  # (text number, word) of every known word
    known: list[str] = []
    sizes: list[int] = []
    for number, text in enumerate(texts):
        for word in text.split():
            keys = _keys(word)
            if keys:  # a lone dash is not a word
                owners.append((number, word))
                known += keys
                sizes.append(len(keys))
    tokens = _heard_tokens(heard)
    if not known or not tokens:
        raise ValueError("alignment needs words on both sides")

    times, matched = _token_times(known, tokens)
    words: list[list[Word]] = [[] for _ in texts]
    first = 0
    for (number, word), size in zip(owners, sizes, strict=True):
        span = times[first : first + size]
        words[number].append(Word(w=word, start_s=span[0][0], end_s=span[-1][1]))
        first += size
    return Alignment(words, matched / len(known))


def share_time(words: Sequence[Word]) -> list[Word]:
    """Give every word a duration: evidence needs ``start_s < end_s``.

    Words without one (ASR returns some, and clamping can make more) share the time of the
    word before them, or of the next one at the start. Empty when no word has a duration.
    """
    groups: list[list[Word]] = []
    waiting: list[Word] = []  # words without a duration before the first one that has it
    for word in words:
        if word.start_s < word.end_s:
            groups.append([*waiting, word])
            waiting = []
        elif groups:
            groups[-1].append(word)
        else:
            waiting.append(word)
    shared: list[Word] = []
    for group in groups:
        spans = _spread([len(word.w) for word in group], group[0].start_s, group[-1].end_s)
        shared += [
            Word(w=word.w, start_s=start_s, end_s=end_s)
            for word, (start_s, end_s) in zip(group, spans, strict=True)
        ]
    return shared


def timed_segments(
    speakers: Sequence[str], texts: Sequence[str], words: Sequence[list[Word]]
) -> list[Segment]:
    """One segment per text, from its first word to its last."""
    segments: list[Segment] = []
    for speaker, text, timed in zip(speakers, texts, words, strict=True):
        before_s = segments[-1].end_s if segments else 0.0
        segments.append(
            Segment(
                start_s=timed[0].start_s if timed else before_s,
                end_s=timed[-1].end_s if timed else before_s,
                speaker=speaker,
                text=text,
                words=share_time(timed),
            )
        )
    return segments


def align_to_script(
    transcript: Transcript, script: ScriptLike, *, audio_id: UUID | None = None
) -> Transcript:
    """The script's exact words and speakers with the timings of an ASR ``transcript``.

    One segment per script turn, ``source`` ``script_aligned``. Logs the coverage, as a
    warning below 95 %: then the audio and the script differ, or the ASR heard it badly.
    """
    texts = [turn.text.strip() for turn in script.turns]
    heard = [word for segment in transcript.segments for word in segment.words]
    alignment = align_words(texts, heard)
    low = alignment.coverage < MIN_COVERAGE
    logger.log(
        logging.WARNING if low else logging.INFO,
        "alignment coverage=%.1f%% audio=%s%s",
        alignment.coverage * 100,
        audio_id or transcript.audio_id,
        f" (below {MIN_COVERAGE:.0%}: check the audio against the script)" if low else "",
    )
    speakers = [turn.speaker_id for turn in script.turns]
    return Transcript(
        audio_id=audio_id or transcript.audio_id,
        source="script_aligned",
        segments=timed_segments(speakers, texts, alignment.words),
    )
