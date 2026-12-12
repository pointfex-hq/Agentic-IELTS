"""Transcript storage and evidence helpers (MASTER_CONTEXT §5, §6, §9).

The pipeline stores one transcript per audio file. MVP transcripts are ``script_aligned``:
one segment per script turn, timed by the TTS step, with no word timings. ``find_quote``
proves that an evidence quote really is in the transcript and says where.
"""

import math
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from listening_core.db.models import Transcript as TranscriptRecord
from listening_core.schemas.transcript import Segment, Transcript

DEFAULT_QUOTE_THRESHOLD = 90.0
DEFAULT_WINDOW_PAD_S = 20.0

_WORD = re.compile(r"[^\W_]+")
_DROP_APOSTROPHES = str.maketrans("", "", "'\u2018\u2019\u02bc`")


class ScriptTurn(Protocol):
    """One spoken turn of a script (``Turn`` in apps/pipeline/models.py)."""

    @property
    def speaker_id(self) -> str: ...

    @property
    def text(self) -> str: ...


class ScriptLike(Protocol):
    """A script with ordered turns (``Script`` in apps/pipeline/models.py)."""

    @property
    def turns(self) -> Sequence[ScriptTurn]: ...


class TimedTurn(ScriptTurn, Protocol):
    """A synthesized turn with its measured position in the audio file."""

    @property
    def start_s(self) -> float: ...

    @property
    def end_s(self) -> float: ...


# TODO(L-08): replace when merged. Check that L-08's AudioArtifact matches this protocol.
# AudioArtifact lives in apps/pipeline, which listening_core must not import.
class AudioArtifactLike(Protocol):
    """The TTS result: ``AudioArtifact.turns`` in the L-08 contract."""

    @property
    def turns(self) -> Sequence[TimedTurn]: ...


def save_transcript(session: Session, audio_id: UUID, transcript: Transcript) -> None:
    """Insert or replace the transcript of one audio file. The caller commits."""
    if transcript.audio_id != audio_id:
        raise ValueError("transcript.audio_id does not match audio_id")
    segments = [segment.model_dump(mode="json") for segment in transcript.segments]
    record = session.scalar(select(TranscriptRecord).where(TranscriptRecord.audio_id == audio_id))
    if record is None:
        record = TranscriptRecord(audio_id=audio_id, source=transcript.source, segments=segments)
        session.add(record)
    else:
        record.source = transcript.source
        record.segments = segments
    session.flush()


def load_transcript(session: Session, audio_id: UUID) -> Transcript | None:
    """Return the stored transcript of an audio file, or None when there is none."""
    record = session.scalar(select(TranscriptRecord).where(TranscriptRecord.audio_id == audio_id))
    if record is None:
        return None
    return Transcript.model_validate(
        {"audio_id": record.audio_id, "source": record.source, "segments": record.segments}
    )


def transcript_from_turns(
    script: ScriptLike, audio: AudioArtifactLike, *, audio_id: UUID
) -> Transcript:
    """Build a ``script_aligned`` transcript with one segment per turn and no word timings."""
    if len(script.turns) != len(audio.turns):
        raise ValueError(
            f"The audio has {len(audio.turns)} turns but the script has {len(script.turns)}."
        )
    segments: list[Segment] = []
    previous_start_s = 0.0
    for number, (turn, timed) in enumerate(zip(script.turns, audio.turns, strict=True), 1):
        if timed.speaker_id != turn.speaker_id or timed.text.strip() != turn.text.strip():
            raise ValueError(f"Audio turn {number} does not match script turn {number}.")
        _check_turn_timing(number, timed.start_s, timed.end_s, previous_start_s)
        previous_start_s = timed.start_s
        segments.append(
            Segment(
                start_s=timed.start_s,
                end_s=timed.end_s,
                speaker=turn.speaker_id,
                text=turn.text.strip(),
                words=[],
            )
        )
    return Transcript(audio_id=audio_id, source="script_aligned", segments=segments)


def _check_turn_timing(number: int, start_s: float, end_s: float, previous_start_s: float) -> None:
    if not (math.isfinite(start_s) and math.isfinite(end_s)):
        raise ValueError(f"Turn {number} has a non-finite timestamp.")
    if not 0 <= start_s <= end_s:
        raise ValueError(f"Turn {number} must satisfy 0 <= start_s <= end_s.")
    if start_s < previous_start_s:
        raise ValueError(f"Turn {number} starts before the previous turn.")


def get_window(
    transcript: Transcript, start_s: float, end_s: float, pad_s: float = DEFAULT_WINDOW_PAD_S
) -> list[Segment]:
    """Return the segments that overlap ``[start_s - pad_s, end_s + pad_s]``."""
    if not all(math.isfinite(value) for value in (start_s, end_s, pad_s)):
        raise ValueError("start_s, end_s and pad_s must be finite")
    if start_s > end_s or pad_s < 0:
        raise ValueError("get_window needs start_s <= end_s and pad_s >= 0")
    low, high = start_s - pad_s, end_s + pad_s
    return [
        segment
        for segment in transcript.segments
        if segment.end_s >= low and segment.start_s <= high
    ]


def full_text(transcript: Transcript, with_speakers: bool = True) -> str:
    """Render the transcript for an LLM prompt: one ``[mm:ss] Speaker: text`` line per segment."""
    lines = []
    for segment in transcript.segments:
        text = " ".join(segment.text.split())
        label = f"{segment.speaker}: " if with_speakers else ""
        lines.append(f"[{_mmss(segment.start_s)}] {label}{text}")
    return "\n".join(lines)


def _mmss(seconds: float) -> str:
    minutes, remainder = divmod(max(0, math.floor(seconds)), 60)
    return f"{minutes:02d}:{remainder:02d}"


@dataclass(frozen=True, slots=True)
class _Token:
    text: str
    start_s: float
    end_s: float


def find_quote(
    transcript: Transcript, quote: str, threshold: float = DEFAULT_QUOTE_THRESHOLD
) -> tuple[float, float, float] | None:
    """Locate ``quote`` in the transcript and return ``(start_s, end_s, score)`` or None.

    Case and punctuation are ignored and a match may cross segment boundaries. Each word
    window is searched with rapidfuzz's partial ratio. The score is then recomputed on the
    whole words the alignment touched, so a short quote cannot match the inside of a longer
    word ("park" in "parking"). Timestamps come from the matched words when the transcript
    has word timings, otherwise from the first and last matched segments (turn level).
    """
    if not 0 <= threshold <= 100:
        raise ValueError("threshold must be between 0 and 100")
    needle = " ".join(_normalized_words(quote))
    tokens = _timed_tokens(transcript)
    if not needle or not tokens:
        return None

    best: tuple[float, float, float] | None = None
    for first in range(len(tokens)):
        last = _window_end(tokens, first, len(needle))
        match = _match_window(needle, tokens[first:last], threshold)
        if match is not None and (best is None or match[2] > best[2]):
            best = match
            if best[2] == 100:
                break
        if last == len(tokens):
            break
    return best


def _normalized_words(text: str) -> list[str]:
    # Casefold can introduce combining sequences, so restore NFKC afterwards.
    folded = unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", text).casefold())
    return _WORD.findall(folded.translate(_DROP_APOSTROPHES))


def _timed_tokens(transcript: Transcript) -> list[_Token]:
    tokens: list[_Token] = []
    for segment in transcript.segments:
        if segment.words:
            for word in segment.words:
                tokens.extend(
                    _Token(text, word.start_s, word.end_s) for text in _normalized_words(word.w)
                )
        else:
            tokens.extend(
                _Token(text, segment.start_s, segment.end_s)
                for text in _normalized_words(segment.text)
            )
    return tokens


def _window_end(tokens: Sequence[_Token], first: int, min_chars: int) -> int:
    """Return the exclusive end of the shortest window from ``first`` with ``min_chars``."""
    length = -1
    for index in range(first, len(tokens)):
        length += len(tokens[index].text) + 1
        if length >= min_chars:
            return index + 1
    return len(tokens)


def _match_window(
    needle: str, window: Sequence[_Token], threshold: float
) -> tuple[float, float, float] | None:
    haystack = " ".join(token.text for token in window)
    alignment = fuzz.partial_ratio_alignment(needle, haystack, score_cutoff=threshold)
    if alignment is None:
        return None
    matched = _tokens_in_span(window, alignment.dest_start, alignment.dest_end)
    score = fuzz.ratio(needle, " ".join(token.text for token in matched))
    if score < threshold:
        return None
    return matched[0].start_s, matched[-1].end_s, score


def _tokens_in_span(window: Sequence[_Token], start: int, end: int) -> list[_Token]:
    matched: list[_Token] = []
    offset = 0
    for token in window:
        token_end = offset + len(token.text)
        if offset < end and token_end > start:
            matched.append(token)
        offset = token_end + 1
    return matched or list(window)
