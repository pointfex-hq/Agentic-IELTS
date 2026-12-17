"""Audio QA: clips made here for ffmpeg, recorded numbers for the rules, the node and the CLI."""

import math
import shutil
import wave
from array import array
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import cli
import pytest
from alembic import command
from alembic.config import Config
from graphs.generation import GenerationState
from qa.audio_qa import (
    AudioQAError,
    Measurement,
    QALimits,
    QAReport,
    evaluate,
    normalize_loudness,
    parse_loudnorm,
    parse_silences,
    qa_audio,
    words_per_minute,
)
from sqlalchemy import Connection
from sqlalchemy.orm import Session

from listening_core.audio_store import LocalAudioStore, audio_key
from listening_core.db.models import Audio, ListeningTest, Section
from listening_core.db.session import database_engine
from listening_core.schemas.transcript import Segment, Transcript
from listening_core.transcripts import save_transcript

if TYPE_CHECKING:
    import audio_qa as node_module
else:
    import nodes.audio_qa as node_module

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg is required to measure real audio",
)
RATE = 16_000
GOOD = Measurement(300.0, -16.2, -3.0, ((10.0, 0.9),))


def _statuses(report: QAReport) -> dict[str, str]:
    return {check.name: check.status for check in report.checks}


def _transcript(words: int, seconds: float, audio_id: UUID | None = None) -> Transcript:
    """Two turns with a pause between them: ``words`` words spoken in ``seconds`` seconds."""
    half = seconds / 2
    return Transcript(
        audio_id=audio_id or uuid4(),
        source="script_aligned",
        segments=[
            Segment(start_s=0, end_s=half, speaker="a", text="word " * (words // 2), words=[]),
            Segment(
                start_s=half + 20,
                end_s=2 * half + 20,
                speaker="b",
                text="word " * (words - words // 2),
                words=[],
            ),
        ],
    )


def _clip(path: Path, peak_db: float, *, gap_s: float = 0.5, tail_s: float = 0.0) -> Path:
    """A 1 kHz tone, ``gap_s`` of silence, the tone again, then ``tail_s`` of silence.

    A tone's loudness is about its peak level when a mono clip plays on two speakers. Above
    0 dB the samples are cut off at full scale, as in a clipped recording.
    """
    gain = 10 ** (peak_db / 20) * 32767
    tone = [
        max(-32767, min(32767, round(gain * math.sin(2 * math.pi * 1000 * i / RATE + 0.3))))
        for i in range(4 * RATE)
    ]
    samples = [*tone, *[0] * round(gap_s * RATE), *tone, *[0] * round(tail_s * RATE)]
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(array("h", samples).tobytes())
    return path


# --------------------------------------------------------------------------- real clips


@needs_ffmpeg
def test_a_good_clip_passes(tmp_path: Path) -> None:
    report = qa_audio(_clip(tmp_path / "good.wav", -16), _transcript(20, 8), target_duration_s=8.5)
    assert report.status == "pass"
    assert set(_statuses(report).values()) == {"pass"}
    assert report.duration_s == pytest.approx(8.5, abs=0.01)
    assert report.loudness_lufs == pytest.approx(-16, abs=0.5)
    assert report.true_peak_dbtp == pytest.approx(-16, abs=0.5)


@needs_ffmpeg
def test_a_quiet_clip_fails(tmp_path: Path) -> None:
    report = qa_audio(_clip(tmp_path / "quiet.wav", -30))
    assert report.status == "fail"
    assert [name for name, status in _statuses(report).items() if status == "fail"] == ["loudness"]


@needs_ffmpeg
def test_a_loud_clipped_clip_fails(tmp_path: Path) -> None:
    report = qa_audio(_clip(tmp_path / "loud.wav", 9))
    assert report.status == "fail"
    assert _statuses(report)["loudness"] == _statuses(report)["true_peak"] == "fail"
    assert report.true_peak_dbtp is not None and report.true_peak_dbtp >= 0


@needs_ffmpeg
@pytest.mark.parametrize("silence", [{"gap_s": 4.0}, {"tail_s": 4.0}])
def test_a_long_silence_fails(tmp_path: Path, silence: dict[str, float]) -> None:
    report = qa_audio(_clip(tmp_path / "gap.wav", -16, **silence))
    assert [name for name, status in _statuses(report).items() if status == "fail"] == [
        "longest_silence"
    ]
    assert report.longest_silence_s == pytest.approx(4.0, abs=0.1)


@needs_ffmpeg
def test_a_silent_clip_fails_and_can_be_stored_as_json(tmp_path: Path) -> None:
    report = qa_audio(_clip(tmp_path / "silent.wav", -200))
    assert report.status == "fail"
    assert report.loudness_lufs is None and report.true_peak_dbtp is None
    assert QAReport.model_validate_json(report.model_dump_json()) == report
    with pytest.raises(AudioQAError, match="silent"):
        normalize_loudness(tmp_path / "silent.wav")


@needs_ffmpeg
@pytest.mark.parametrize("suffix", [".wav", ".mp3"])
def test_normalize_loudness_fixes_a_quiet_clip_and_keeps_its_timing(
    tmp_path: Path, suffix: str
) -> None:
    quiet = _clip(tmp_path / "quiet.wav", -30)
    if suffix == ".mp3":
        from tts.synthesize import _convert_to_mp3

        quiet = tmp_path / "quiet.mp3"
        _convert_to_mp3(tmp_path / "quiet.wav", quiet)
    before = qa_audio(quiet)
    original = quiet.read_bytes()

    fixed = normalize_loudness(quiet)

    assert fixed == tmp_path / f"quiet.normalized{suffix}"
    assert quiet.read_bytes() == original
    after = qa_audio(fixed)
    assert (before.status, after.status) == ("fail", "pass")
    assert after.loudness_lufs == pytest.approx(-16, abs=0.5)
    assert after.duration_s == pytest.approx(before.duration_s, abs=0.1)


@needs_ffmpeg
def test_a_file_that_is_not_audio_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "notes.mp3"
    path.write_text("not audio")
    with pytest.raises(AudioQAError):
        qa_audio(path)


# --------------------------------------------------------------------------- rules


def test_missing_ffmpeg_is_explained(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(AudioQAError, match="needs ffprobe on PATH"):
        qa_audio(tmp_path / "clip.mp3")


def test_parse_ffmpeg_output() -> None:
    log = """[Parsed_silencedetect_0 @ 0x1] silence_start: -0.002
[Parsed_silencedetect_0 @ 0x1] silence_end: 1.5 | silence_duration: 1.502
[silencedetect @ 0x1] silence_start: 8.25
[Parsed_loudnorm_1 @ 0x2]
{
	"input_i" : "-inf",
	"input_tp" : "-18.06",
	"input_lra" : "0.00",
	"input_thresh" : "-31.75",
	"normalization_type" : "dynamic",
	"target_offset" : "0.03"
}
"""
    assert parse_silences(log, 10.0) == ((0.0, 1.5), (8.25, 1.75))  # the last one never ends
    values = parse_loudnorm(log)
    assert values["input_i"] == -math.inf and values["input_tp"] == -18.06
    with pytest.raises(AudioQAError):
        parse_loudnorm("no json here")


@pytest.mark.parametrize(
    ("measured", "check", "status"),
    [
        (GOOD, "loudness", "pass"),
        (Measurement(300, -18.0, -3, ()), "loudness", "pass"),  # the limits themselves pass
        (Measurement(300, -14.0, -3, ()), "loudness", "pass"),
        (Measurement(300, -18.1, -3, ()), "loudness", "fail"),
        (Measurement(300, -13.9, -3, ()), "loudness", "fail"),
        (Measurement(300, None, None, ((0, 300),)), "loudness", "fail"),
        (Measurement(300, -16, -1.0, ()), "true_peak", "pass"),
        (Measurement(300, -16, -0.5, ()), "true_peak", "warning"),
        (Measurement(300, -16, 0.0, ()), "true_peak", "fail"),
        (Measurement(300, -16, -3, ((5, 3.0),)), "longest_silence", "pass"),
        (Measurement(300, -16, -3, ((5, 1.0), (9, 3.1), (20, 2.0))), "longest_silence", "fail"),
        (Measurement(210, -16, -3, ()), "duration", "pass"),
        (Measurement(390, -16, -3, ()), "duration", "pass"),
        (Measurement(209, -16, -3, ()), "duration", "fail"),
        (Measurement(391, -16, -3, ()), "duration", "fail"),
    ],
)
def test_limits(measured: Measurement, check: str, status: str) -> None:
    report = evaluate(measured, target_duration_s=300)
    assert _statuses(report)[check] == status
    assert (report.status == "fail") == ("fail" in _statuses(report).values())


def test_speaking_rate_ignores_pauses_and_only_warns() -> None:
    assert words_per_minute(_transcript(150, 60)) == pytest.approx(150)
    for words, status in ((130, "pass"), (170, "pass"), (129, "warning"), (172, "warning")):
        report = evaluate(GOOD, _transcript(words, 60))
        assert _statuses(report)["speaking_rate"] == status
        assert report.status == "pass"
    empty = Transcript(audio_id=uuid4(), source="asr", segments=[])
    assert words_per_minute(empty) is None


def test_unknown_section_and_transcript_are_skipped_not_passed() -> None:
    statuses = _statuses(evaluate(GOOD))
    assert statuses["duration"] == statuses["speaking_rate"] == "skipped"


def test_limits_can_be_changed() -> None:
    limits = QALimits(target_lufs=-23, lufs_tolerance=1)
    assert _statuses(evaluate(GOOD, limits=limits))["loudness"] == "fail"


def test_readable_report() -> None:
    lines = evaluate(Measurement(300, -25, -3, ((12.5, 4.0),)), target_duration_s=300).lines()
    assert lines[0] == "Audio QA: FAIL"
    assert any(
        "loudness" in line and "-25.0 LUFS" in line and "too quiet" in line for line in lines
    )
    assert any("4.0 s" in line and "starts at 12.5 s" in line for line in lines)


# --------------------------------------------------------------------------- node and CLI


@pytest.fixture
def connection() -> Iterator[Connection]:
    command.upgrade(Config("apps/api/alembic.ini"), "head")
    engine = database_engine()
    with engine.connect() as connection:
        outer = connection.begin()
        try:
            yield connection
        finally:
            outer.rollback()
    engine.dispose()


@pytest.fixture
def sessions(connection: Connection) -> Callable[[], Session]:
    return partial(Session, bind=connection, join_transaction_mode="create_savepoint")


@pytest.fixture
def store(tmp_path: Path) -> LocalAudioStore:
    return LocalAudioStore(tmp_path / "store")


def _stored_audio(sessions: Callable[[], Session], store: LocalAudioStore) -> UUID:
    audio_id = uuid4()
    with sessions() as session, session.begin():
        session.add(
            Audio(
                id=audio_id,
                storage_key=audio_key(audio_id),
                duration_s=300,
                source="tts",
                speakers=[],
                qa_status="pending",
            )
        )
        session.flush()
        save_transcript(session, audio_id, _transcript(150, 60, audio_id))
    store.put(audio_key(audio_id), b"the stored bytes")
    return audio_id


def _fake_qa(monkeypatch: pytest.MonkeyPatch, measured: Measurement) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def fake(path: Path, transcript: Transcript | None, **options: Any) -> QAReport:
        calls.append({"bytes": path.read_bytes(), "suffix": path.suffix, **options})
        return evaluate(measured, transcript, **options)

    monkeypatch.setattr(node_module, "qa_audio", fake)
    return calls


def test_node_saves_a_pass_and_lets_the_run_go_on(
    sessions: Callable[[], Session], store: LocalAudioStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    audio_id = _stored_audio(sessions, store)
    calls = _fake_qa(monkeypatch, GOOD)
    state = GenerationState(section_no=1, audio_id=audio_id)

    assert node_module.audio_qa(state, session_factory=sessions, store=store) == state

    assert calls[0]["bytes"] == b"the stored bytes" and calls[0]["suffix"] == ".mp3"
    assert calls[0]["target_duration_s"] == 300  # blueprint target of section 1
    with sessions() as session:
        audio = session.get_one(Audio, audio_id)
        assert (audio.qa_status, audio.loudness_lufs) == ("pass", -16.2)
        report = QAReport.model_validate(audio.qa_report)
        assert report.words_per_minute == pytest.approx(150)


def test_node_sends_a_bad_clip_to_a_human(
    sessions: Callable[[], Session], store: LocalAudioStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    audio_id = _stored_audio(sessions, store)
    _fake_qa(monkeypatch, Measurement(300, None, None, ((0, 300),)))
    state = GenerationState(section_no=1, audio_id=audio_id)
    result = node_module.audio_qa(state, session_factory=sessions, store=store)
    assert result.status == "needs_human"
    with sessions() as session:
        audio = session.get_one(Audio, audio_id)
        assert (audio.qa_status, audio.loudness_lufs) == ("fail", None)
    with pytest.raises(ValueError, match="audio_id"):
        node_module.audio_qa(GenerationState(section_no=1), session_factory=sessions)


def test_the_section_using_the_audio_gives_the_target(
    sessions: Callable[[], Session], store: LocalAudioStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    audio_id = _stored_audio(sessions, store)
    calls = _fake_qa(monkeypatch, GOOD)
    check = partial(node_module.check_stored_audio, audio_id, session_factory=sessions, store=store)
    check()
    for number in (4, 3):
        with sessions() as session, session.begin():
            test = ListeningTest(title="QA", status="draft", blueprint={})
            session.add(test)
            session.flush()
            session.add(
                Section(test_id=test.id, section_no=number, audio_id=audio_id, instructions="")
            )
        check()
    # no section yet, then section 4 (360 s), then sections 3 and 4: ambiguous
    assert [call["target_duration_s"] for call in calls] == [None, 360, None]


def test_missing_audio_changes_nothing(
    sessions: Callable[[], Session], store: LocalAudioStore
) -> None:
    with pytest.raises(LookupError, match="no audio with id"):
        node_module.check_stored_audio(uuid4(), session_factory=sessions, store=store)
    audio_id = _stored_audio(sessions, store)
    store.delete(audio_key(audio_id))
    with pytest.raises(LookupError, match="audio store"):
        node_module.check_stored_audio(audio_id, session_factory=sessions, store=store)
    with sessions() as session:
        assert session.get_one(Audio, audio_id).qa_status == "pending"


def test_cli_checks_a_file_without_a_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    clip = tmp_path / "clip.mp3"
    clip.write_bytes(b"audio")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(cli, "qa_audio", lambda path, **options: evaluate(GOOD, **options))
    assert cli.main(["qa", str(clip), "--section", "1"]) == cli.QA_PASS
    assert "Audio QA: PASS" in capsys.readouterr().out
    assert cli.main(["qa", str(clip), "--section", "4"]) == cli.QA_PASS  # 252 to 468 s

    quiet = Measurement(300, -30, -10, ())
    monkeypatch.setattr(cli, "qa_audio", lambda path, **options: evaluate(quiet, **options))
    assert cli.main(["qa", str(clip)]) == cli.QA_FAIL
    assert "too quiet" in capsys.readouterr().out

    assert cli.main(["qa", str(tmp_path / "missing.mp3")]) == cli.QA_ERROR
    assert "neither an audio ID nor a file" in capsys.readouterr().err


def test_cli_checks_a_stored_audio_by_id(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    audio_id = uuid4()
    asked: list[tuple[UUID, int | None]] = []

    def fake(audio: UUID, *, session_factory: object, section_no: int | None) -> QAReport:
        asked.append((audio, section_no))
        return evaluate(GOOD)

    monkeypatch.setattr(cli, "check_stored_audio", fake)
    assert cli.main(["qa", str(audio_id), "--section", "2"]) == cli.QA_PASS
    assert asked == [(audio_id, 2)]

    def missing(audio: UUID, **_: object) -> QAReport:
        raise LookupError(f"no audio with id {audio}")

    monkeypatch.setattr(cli, "check_stored_audio", missing)
    assert cli.main(["qa", str(audio_id)]) == cli.QA_ERROR
    assert f"no audio with id {audio_id}" in capsys.readouterr().err
