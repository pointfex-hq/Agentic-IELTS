from collections.abc import Iterator
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from listening_core.db.models import Audio
from listening_core.db.models import Transcript as TranscriptRecord
from listening_core.db.session import database_engine
from listening_core.schemas.transcript import Segment, Transcript, Word
from listening_core.transcripts import (
    DEFAULT_QUOTE_THRESHOLD,
    find_quote,
    full_text,
    get_window,
    load_transcript,
    save_transcript,
    transcript_from_turns,
)

AUDIO_ID = UUID("00000000-0000-4000-8000-000000000011")


def _segment(start_s: float, end_s: float, speaker: str, text: str) -> Segment:
    return Segment(start_s=start_s, end_s=end_s, speaker=speaker, text=text, words=[])


def _turn_level() -> Transcript:
    return Transcript(
        audio_id=AUDIO_ID,
        source="script_aligned",
        segments=[
            _segment(0.0, 4.0, "Maya", "Good morning, Riverside Sports Centre."),
            _segment(4.5, 9.0, "Elliot", "Hello. I'd like to book a court for Saturday morning."),
            _segment(9.5, 14.0, "Maya", "Certainly. The badminton courts open at nine thirty,"),
            _segment(14.5, 19.0, "Maya", "and you'll need to bring your membership card."),
            _segment(60.0, 64.0, "Elliot", "Is there any parking nearby?"),
            _segment(64.5, 70.0, "Maya", "Yes, the car park behind the hall is free."),
        ],
    )


def _word_level() -> Transcript:
    words = [
        Word(w=w, start_s=start_s, end_s=end_s)
        for w, start_s, end_s in [
            ("Please", 20.0, 20.3),
            ("meet", 20.3, 20.6),
            ("at", 20.6, 20.7),
            ("the", 20.7, 20.8),
            ("north", 20.8, 21.2),
            ("entrance.", 21.2, 21.9),
        ]
    ]
    segment = Segment(
        start_s=20.0,
        end_s=21.9,
        speaker="Guide",
        text="Please meet at the north entrance.",
        words=words,
    )
    return Transcript(audio_id=AUDIO_ID, source="asr", segments=[segment])


# ---------------------------------------------------------------- find_quote


def test_find_quote_exact_returns_the_turn_timestamps() -> None:
    quote = "I'd like to book a court for Saturday morning."
    assert find_quote(_turn_level(), quote) == (4.5, 9.0, 100.0)


def test_find_quote_ignores_case_and_punctuation() -> None:
    quote = "THE BADMINTON COURTS OPEN AT NINE-THIRTY"
    assert find_quote(_turn_level(), quote) == (9.5, 14.0, 100.0)


def test_find_quote_crosses_segment_boundaries() -> None:
    quote = "open at nine thirty and you'll need to bring your membership card"
    assert find_quote(_turn_level(), quote) == (9.5, 19.0, 100.0)


@pytest.mark.parametrize(
    "quote",
    [
        "The courts start at half past nine.",
        "You must show an ID card when you arrive.",
        "The swimming pool is closed for repairs.",
    ],
)
def test_find_quote_rejects_a_paraphrase_or_a_missing_sentence(quote: str) -> None:
    assert find_quote(_turn_level(), quote) is None


@pytest.mark.parametrize("quote", ["", "   ", "?!, ..."])
def test_find_quote_returns_none_for_an_empty_quote(quote: str) -> None:
    assert find_quote(_turn_level(), quote) is None


def test_find_quote_does_not_match_inside_a_longer_word() -> None:
    assert find_quote(_turn_level(), "member") is None
    assert find_quote(_turn_level(), "park") == (64.5, 70.0, 100.0)


def test_find_quote_threshold_is_configurable() -> None:
    quote = "you'll need to bring your membreship card"
    found = find_quote(_turn_level(), quote)
    assert found is not None
    start_s, end_s, score = found
    assert (start_s, end_s) == (14.5, 19.0)
    assert DEFAULT_QUOTE_THRESHOLD <= score < 100
    assert find_quote(_turn_level(), quote, threshold=99) is None


def test_find_quote_uses_word_timestamps_when_present() -> None:
    assert find_quote(_word_level(), "meet at the north entrance") == (20.3, 21.9, 100.0)


def test_find_quote_handles_an_empty_transcript() -> None:
    empty = Transcript(audio_id=AUDIO_ID, source="script_aligned", segments=[])
    assert find_quote(empty, "anything") is None


@pytest.mark.parametrize("threshold", [-1, 100.5])
def test_find_quote_rejects_an_invalid_threshold(threshold: float) -> None:
    with pytest.raises(ValueError, match="threshold"):
        find_quote(_turn_level(), "nine thirty", threshold=threshold)


# ---------------------------------------------------------------- get_window


def _texts(segments: list[Segment]) -> list[str]:
    return [segment.text for segment in segments]


def test_get_window_pads_twenty_seconds_by_default() -> None:
    window = get_window(_turn_level(), 60.0, 62.0)
    assert _texts(window) == _texts(_turn_level().segments[4:])


def test_get_window_includes_segments_that_touch_the_edges() -> None:
    window = get_window(_turn_level(), 14.0, 14.0, pad_s=0)
    assert _texts(window) == ["Certainly. The badminton courts open at nine thirty,"]


def test_get_window_with_padding_reaches_neighbouring_segments() -> None:
    window = get_window(_turn_level(), 10.0, 12.0, pad_s=20)
    assert _texts(window) == _texts(_turn_level().segments[:4])


@pytest.mark.parametrize(
    ("start_s", "end_s", "pad_s"), [(5, 4, 0), (1, 2, -1), (0, float("nan"), 0)]
)
def test_get_window_rejects_invalid_ranges(start_s: float, end_s: float, pad_s: float) -> None:
    with pytest.raises(ValueError):
        get_window(_turn_level(), start_s, end_s, pad_s=pad_s)


# ---------------------------------------------------------------- full_text


def test_full_text_has_one_timestamped_line_per_segment() -> None:
    lines = full_text(_turn_level()).splitlines()
    assert lines[0] == "[00:00] Maya: Good morning, Riverside Sports Centre."
    assert lines[1] == "[00:04] Elliot: Hello. I'd like to book a court for Saturday morning."
    assert lines[-1] == "[01:04] Maya: Yes, the car park behind the hall is free."
    assert len(lines) == len(_turn_level().segments)


def test_full_text_can_omit_speakers_and_keeps_one_line_per_segment() -> None:
    transcript = Transcript(
        audio_id=AUDIO_ID,
        source="script_aligned",
        segments=[_segment(125.9, 130.0, "Maya", "First line\n[00:00] Fake: second line")],
    )
    assert full_text(transcript, with_speakers=False) == (
        "[02:05] First line [00:00] Fake: second line"
    )


# ---------------------------------------------------------------- transcript_from_turns


@dataclass(frozen=True)
class _Turn:
    speaker_id: str
    text: str


@dataclass(frozen=True)
class _TimedTurn:
    speaker_id: str
    text: str
    start_s: float
    end_s: float


@dataclass(frozen=True)
class _Script:
    turns: list[_Turn]


@dataclass(frozen=True)
class _Audio:
    turns: list[_TimedTurn]


_SCRIPT = _Script(
    [_Turn("Maya", "Good morning. "), _Turn("Elliot", "Hello, I'd like to book a court.")]
)


def _audio(*timings: tuple[float, float]) -> _Audio:
    return _Audio(
        [
            _TimedTurn(turn.speaker_id, turn.text, start_s, end_s)
            for turn, (start_s, end_s) in zip(_SCRIPT.turns, timings, strict=True)
        ]
    )


def test_transcript_from_turns_builds_one_segment_per_turn() -> None:
    transcript = transcript_from_turns(_SCRIPT, _audio((0.0, 1.5), (2.1, 4.0)), audio_id=AUDIO_ID)
    assert transcript == Transcript(
        audio_id=AUDIO_ID,
        source="script_aligned",
        segments=[
            _segment(0.0, 1.5, "Maya", "Good morning."),
            _segment(2.1, 4.0, "Elliot", "Hello, I'd like to book a court."),
        ],
    )


def test_transcript_from_turns_rejects_a_turn_count_mismatch() -> None:
    audio = _Audio(_audio((0.0, 1.5), (2.1, 4.0)).turns[:1])
    with pytest.raises(ValueError, match="1 turns but the script has 2"):
        transcript_from_turns(_SCRIPT, audio, audio_id=AUDIO_ID)


def test_transcript_from_turns_rejects_turns_that_do_not_match_the_script() -> None:
    audio = _Audio(
        [_TimedTurn("Elliot", "Good morning.", 0.0, 1.5), _audio((0, 1), (2, 4)).turns[1]]
    )
    with pytest.raises(ValueError, match="Audio turn 1 does not match"):
        transcript_from_turns(_SCRIPT, audio, audio_id=AUDIO_ID)


@pytest.mark.parametrize(
    "timings",
    [((0.0, 1.5), (4.0, 2.1)), ((-0.5, 1.5), (2.1, 4.0)), ((2.0, 3.0), (1.0, 4.0))],
)
def test_transcript_from_turns_rejects_invalid_timings(
    timings: tuple[tuple[float, float], tuple[float, float]],
) -> None:
    with pytest.raises(ValueError, match="Turn"):
        transcript_from_turns(_SCRIPT, _audio(*timings), audio_id=AUDIO_ID)


# ---------------------------------------------------------------- save / load (PostgreSQL)


@pytest.fixture
def db() -> Iterator[Session]:
    command.upgrade(Config("apps/api/alembic.ini"), "head")
    with Session(database_engine()) as session:
        yield session
        session.rollback()


def _audio_row(db: Session) -> UUID:
    audio = Audio(
        storage_key=f"tests/{uuid4()}.wav",
        duration_s=70.0,
        source="tts",
        speakers=[],
        qa_status="pending",
    )
    db.add(audio)
    db.flush()
    return audio.id


def test_save_and_load_round_trip_keeps_turn_and_word_timestamps(db: Session) -> None:
    audio_id = _audio_row(db)
    transcript = Transcript(
        audio_id=audio_id,
        source="asr",
        segments=[*_turn_level().segments, *_word_level().segments],
    )
    save_transcript(db, audio_id, transcript)
    assert load_transcript(db, audio_id) == transcript


def test_save_transcript_replaces_the_stored_transcript(db: Session) -> None:
    audio_id = _audio_row(db)
    save_transcript(db, audio_id, _turn_level().model_copy(update={"audio_id": audio_id}))
    replacement = _word_level().model_copy(update={"audio_id": audio_id})
    save_transcript(db, audio_id, replacement)
    assert load_transcript(db, audio_id) == replacement
    count = db.scalar(
        select(func.count())
        .select_from(TranscriptRecord)
        .where(TranscriptRecord.audio_id == audio_id)
    )
    assert count == 1


def test_load_transcript_returns_none_when_missing(db: Session) -> None:
    assert load_transcript(db, uuid4()) is None


def test_save_transcript_rejects_a_different_audio_id(db: Session) -> None:
    with pytest.raises(ValueError, match="does not match"):
        save_transcript(db, _audio_row(db), _turn_level())
