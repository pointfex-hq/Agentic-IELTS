"""Focused tests for L-08 multi-speaker TTS synthesis."""

from __future__ import annotations

import io
import shutil
import subprocess
import wave
from collections.abc import Callable, Iterator, Mapping, Sequence
from functools import partial
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, cast
from uuid import uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from graphs.generation import GenerationState, build_generation_graph, create_generation_run
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from models import PlantedFact, Script, Speaker, Turn
from pytest import MonkeyPatch
from sqlalchemy import Connection
from sqlalchemy.orm import Session
from tts.base import (
    ElevenLabsTTSProvider,
    GoogleCloudTTSProvider,
    TTSProvider,
    TTSProviderError,
    VoiceInfo,
)
from tts.synthesize import (
    AudioArtifact,
    TimedTurn,
    _combine_wav_turns,
    _load_voice_config,
    _normalize_provider_audio,
    _request_cache_path,
    _retry_list_voices,
    _retry_synthesize,
    _script_hash,
    _seeded_pauses,
    _voice_map,
    _wav_duration_s,
    _write_request_cache,
    select_voice,
    synthesize_script,
)

from listening_core.db.models import Audio
from listening_core.db.session import database_engine
from listening_core.schemas.question_bank import QuestionType
from listening_core.transcripts import load_transcript

if TYPE_CHECKING:
    from plan_section import plan_section
    from store_transcript import store_transcript
    from synthesize_audio import (
        AudioTurn,
        SynthesizedAudio,
        audio_setup_problem,
        synthesize_audio,
        voice_setup_problem,
    )
    from transcribe_align import transcribe_align
else:
    from nodes.plan_section import plan_section
    from nodes.store_transcript import store_transcript
    from nodes.synthesize_audio import (
        AudioTurn,
        SynthesizedAudio,
        audio_setup_problem,
        synthesize_audio,
        voice_setup_problem,
    )
    from nodes.transcribe_align import transcribe_align

_synthesis_node = import_module("nodes.synthesize_audio")
_provider_from_env = cast(
    Callable[[Mapping[str, str] | None], TTSProvider],
    _synthesis_node._provider_from_env,
)

HAS_FFMPEG = shutil.which("ffmpeg") is not None


def _wav(duration_s: float = 0.05) -> bytes:
    sample_rate = 8000
    frame_count = int(sample_rate * duration_s)
    output = io.BytesIO()
    with wave.open(output, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(b"\x00\x00" * frame_count)
    return output.getvalue()


class FakeProvider:
    name = "fake"

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.option_calls: list[dict[str, object]] = []
        self.failures = 0
        self.list_failures = 0
        self.list_calls = 0
        self.voices = [
            VoiceInfo("voice-a", "British 1", ("en-GB",), gender="female"),
            VoiceInfo("voice-b", "British 2", ("en-GB",), gender="female"),
            VoiceInfo("voice-c", "North American", ("en-US",), gender="male"),
            VoiceInfo("voice-d", "Australian", ("en-AU",), gender="female"),
        ]

    def synthesize(self, text: str, voice: str, **opts: object) -> bytes:
        self.calls.append((text, voice))
        self.option_calls.append(dict(opts))
        if self.failures:
            self.failures -= 1
            raise TTSProviderError("ElevenLabs returned HTTP 503")
        return _wav(0.05)

    def list_voices(self) -> list[VoiceInfo]:
        self.list_calls += 1
        if self.list_failures:
            self.list_failures -= 1
            raise TTSProviderError("Google Cloud Text-to-Speech returned HTTP 503")
        return self.voices


class FakeStore:
    def __init__(self) -> None:
        self.put_calls: list[tuple[str, bytes | Path, str]] = []

    def put(
        self,
        key: str,
        data: bytes | Path,
        content_type: str = "audio/mpeg",
    ) -> None:
        payload = data.read_bytes() if isinstance(data, Path) else data
        self.put_calls.append((key, payload, content_type))

    def open(self, key: str) -> io.BytesIO:
        del key
        return io.BytesIO()

    def exists(self, key: str) -> bool:
        del key
        return True

    def delete(self, key: str) -> None:
        del key


def _script() -> Script:
    return Script(
        turns=[
            Turn(speaker_id="a", text="Hello."),
            Turn(speaker_id="b", text="Good morning."),
        ],
        speakers=[
            Speaker(
                id="a",
                accent="british",
                gender="female",
                voice_id="voice-a",
            ),
            Speaker(
                id="b",
                accent="north_american",
                gender="male",
                voice_id="voice-b",
            ),
        ],
        planted_facts=[
            PlantedFact(
                id="hotel",
                text="Hello.",
                question_type_hint=QuestionType.SHORT_ANSWER,
            )
        ],
    )


def _four_speaker_script() -> Script:
    return Script(
        turns=[
            Turn(speaker_id="a", text="First."),
            Turn(speaker_id="b", text="Second."),
            Turn(speaker_id="c", text="Third."),
            Turn(speaker_id="d", text="Fourth."),
        ],
        speakers=[
            Speaker(id="a", accent="british", gender="female", voice_id="voice-a"),
            Speaker(id="b", accent="british", gender="female", voice_id="voice-b"),
            Speaker(id="c", accent="north_american", gender="male", voice_id="voice-c"),
            Speaker(id="d", accent="australian", gender="female", voice_id="voice-d"),
        ],
        planted_facts=_script().planted_facts,
    )


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg is required for real MP3 output")
def test_synthesize_script_turn_order_timings_and_cache(tmp_path: Path) -> None:
    provider = FakeProvider()
    script = _script()

    first = synthesize_script(
        script,
        provider,
        seed=17,
        pause_min_s=0.4,
        pause_max_s=0.4,
        cache_dir=tmp_path / "cache",
        output_dir=tmp_path / "output",
    )

    assert provider.calls == [("Hello.", "voice-a"), ("Good morning.", "voice-b")]
    assert first.path.is_file()
    assert first.wav_path.is_file()
    assert first.duration_s == 0.5
    assert first.sample_rate == 8000
    assert first.turns[0].speaker_id == "a"
    assert first.turns[0].start_s == 0.0
    assert first.turns[0].end_s == 0.05
    assert first.turns[1].speaker_id == "b"
    assert first.turns[1].start_s == 0.45
    assert first.turns[1].end_s == 0.5
    assert [turn.index for turn in first.turns] == [0, 1]

    calls_before = len(provider.calls)
    list_calls_before = provider.list_calls
    second = synthesize_script(
        script,
        provider,
        seed=17,
        pause_min_s=0.4,
        pause_max_s=0.4,
        cache_dir=tmp_path / "cache",
        output_dir=tmp_path / "output",
    )
    assert len(provider.calls) == calls_before
    assert provider.list_calls == list_calls_before
    assert second.turns == first.turns

    different_options = synthesize_script(
        script,
        provider,
        seed=17,
        pause_min_s=0.4,
        pause_max_s=0.4,
        cache_dir=tmp_path / "cache",
        output_dir=tmp_path / "output",
        provider_options={"model_id": "different-model"},
    )
    assert len(provider.calls) == calls_before + 2
    assert different_options.path != second.path


def test_valid_cache_hit_skips_all_provider_calls(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    provider = FakeProvider()
    script = _script()
    config = _load_voice_config()
    selected_voices = {"a": "voice-a", "b": "voice-b"}
    request_hash = _script_hash(
        script,
        provider.name,
        config,
        {},
        {},
        0,
        0.4,
        0.9,
    )
    content_hash = _script_hash(
        script,
        provider.name,
        config,
        selected_voices,
        {},
        0,
        0.4,
        0.9,
    )
    _write_request_cache(
        _request_cache_path(tmp_path, request_hash),
        request_hash,
        content_hash,
        selected_voices,
    )
    cached_artifact = AudioArtifact(
        path=tmp_path / "cached.mp3",
        wav_path=tmp_path / "cached.wav",
        duration_s=0.1,
        sample_rate=8000,
        speakers=["a", "b"],
        turns=[TimedTurn(0, "a", "Hello.", 0.0, 0.05)],
    )
    monkeypatch.setattr(
        "tts.synthesize._load_cached_artifact",
        lambda *_: cached_artifact,
    )

    artifact = synthesize_script(script, provider, cache_dir=tmp_path)

    assert artifact is cached_artifact
    assert provider.list_calls == 0
    assert provider.calls == []


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg is required for real MP3 output")
def test_synthesize_script_four_speakers_and_turn_indices(tmp_path: Path) -> None:
    provider = FakeProvider()
    script = _four_speaker_script()

    artifact = synthesize_script(
        script,
        provider,
        pause_min_s=0.01,
        pause_max_s=0.01,
        cache_dir=tmp_path / "cache",
    )

    assert provider.calls == [
        ("First.", "voice-a"),
        ("Second.", "voice-b"),
        ("Third.", "voice-c"),
        ("Fourth.", "voice-d"),
    ]
    assert [turn.index for turn in artifact.turns] == [0, 1, 2, 3]
    assert [turn.speaker_id for turn in artifact.turns] == ["a", "b", "c", "d"]


def test_synthesize_script_retries_transient_errors() -> None:
    provider = FakeProvider()
    provider.failures = 3
    waits: list[float] = []
    audio = _retry_synthesize(
        provider,
        "Hello.",
        "voice-a",
        retry_delay_s=0.25,
        sleep=waits.append,
    )

    assert audio == _wav()
    assert len(provider.calls) == 4
    assert waits == [0.25, 0.5, 1.0]


def test_synthesize_script_stops_after_three_retries() -> None:
    provider = FakeProvider()
    provider.failures = 10

    with pytest.raises(TTSProviderError, match="HTTP 503"):
        _retry_synthesize(provider, "Hello.", "voice-a", retry_delay_s=0)

    assert len(provider.calls) == 4


def test_voice_listing_retries_transient_errors() -> None:
    provider = FakeProvider()
    provider.list_failures = 2

    voices = _retry_list_voices(provider, retry_delay_s=0, sleep=lambda _: None)

    assert voices == provider.voices
    assert provider.list_calls == 3


@pytest.mark.parametrize(
    "message",
    ["ElevenLabs returned HTTP 400", "ElevenLabs returned HTTP 401"],
)
def test_synthesize_script_does_not_retry_permanent_http_errors(
    message: str,
) -> None:
    class PermanentErrorProvider(FakeProvider):
        def synthesize(self, text: str, voice: str, **opts: object) -> bytes:
            self.calls.append((text, voice))
            self.option_calls.append(dict(opts))
            raise TTSProviderError(message)

    provider = PermanentErrorProvider()
    with pytest.raises(TTSProviderError, match=message):
        _retry_synthesize(provider, "Hello.", "voice-a", retry_delay_s=0)

    assert len(provider.calls) == 1


def test_synthesize_script_retries_transport_errors() -> None:
    class TransportErrorProvider(FakeProvider):
        def synthesize(self, text: str, voice: str, **opts: object) -> bytes:
            self.calls.append((text, voice))
            self.option_calls.append(dict(opts))
            if len(self.calls) == 1:
                try:
                    raise httpx.ConnectError("connection reset")
                except httpx.ConnectError as cause:
                    raise TTSProviderError("ElevenLabs connection failed") from cause
            return _wav()

    provider = TransportErrorProvider()
    audio = _retry_synthesize(provider, "Hello.", "voice-a", retry_delay_s=0)

    assert audio == _wav()
    assert len(provider.calls) == 2


def test_auto_voice_selection_and_pauses_are_seeded_and_distinct() -> None:
    provider = FakeProvider()
    script = Script(
        turns=[
            Turn(speaker_id="a", text="First."),
            Turn(speaker_id="b", text="Second."),
            Turn(speaker_id="c", text="Third."),
        ],
        speakers=[
            Speaker(id="a", accent="british", gender="female"),
            Speaker(id="b", accent="british", gender="female"),
            Speaker(id="c", accent="north_american", gender="male"),
        ],
        planted_facts=_script().planted_facts,
    )

    first_voice_map = _voice_map(script, provider, seed=23, voice_config=None)
    second_voice_map = _voice_map(script, provider, seed=23, voice_config=None)
    first_voice_ids = [selection.voice_id for selection in first_voice_map.values()]
    second_voice_ids = [selection.voice_id for selection in second_voice_map.values()]

    assert first_voice_ids == second_voice_ids
    assert len(set(first_voice_ids)) == 3
    assert first_voice_ids[2] == "voice-c"

    first_pauses = _seeded_pauses(23, 0.4, 0.9, 2)
    second_pauses = _seeded_pauses(23, 0.4, 0.9, 2)
    assert first_pauses == second_pauses
    assert all(0.4 <= pause <= 0.9 for pause in first_pauses)

    wav_bytes, sample_rate, turns, duration_s = _combine_wav_turns(
        [
            (_wav(), _wav_duration_s(_wav()), "a", "First."),
            (_wav(), _wav_duration_s(_wav()), "b", "Second."),
            (_wav(), _wav_duration_s(_wav()), "c", "Third."),
        ],
        first_pauses,
    )
    with wave.open(io.BytesIO(wav_bytes), "rb") as wav_file:
        actual_duration = wav_file.getnframes() / wav_file.getframerate()
    assert sample_rate == 8000
    assert duration_s == pytest.approx(actual_duration)
    assert turns[1].start_s - turns[0].end_s == pytest.approx(
        round(sample_rate * first_pauses[0]) / sample_rate
    )


def test_voice_assignment_reserves_voices_for_constrained_speakers() -> None:
    provider = FakeProvider()
    provider.voices = [
        VoiceInfo("voice-a", "British female", ("en-GB",), gender="female"),
        VoiceInfo("voice-b", "American female", ("en-US",), gender="female"),
    ]
    speakers = {
        "broad": Speaker(id="broad", accent="mixed", gender="female"),
        "british": Speaker(id="british", accent="british", gender="female"),
    }
    voice_config = {
        "accents": {
            "mixed": {"language_codes": ["en-GB", "en-US"], "labels": []},
            "british": {"language_codes": ["en-GB"], "labels": []},
        }
    }

    def select_voices_in_order(speaker_order: list[str]) -> dict[str, str]:
        script = Script(
            turns=[
                Turn(speaker_id=speaker_id, text=f"Turn for {speaker_id}.")
                for speaker_id in speaker_order
            ],
            speakers=[speakers[speaker_id] for speaker_id in speaker_order],
            planted_facts=_script().planted_facts,
        )
        return {
            speaker_id: selection.voice_id
            for speaker_id, selection in _voice_map(
                script,
                provider,
                seed=0,
                voice_config=voice_config,
            ).items()
        }

    broad_first = select_voices_in_order(["broad", "british"])
    constrained_first = select_voices_in_order(["british", "broad"])

    assert (
        broad_first
        == constrained_first
        == {
            "broad": "voice-b",
            "british": "voice-a",
        }
    )
    assert len(set(broad_first.values())) == 2
    assert len(set(constrained_first.values())) == 2


def test_cache_hash_includes_provider_options() -> None:
    script = _script()
    voice_config: Mapping[str, object] = {"accents": {}}
    selected_voices = {"a": "voice-a", "b": "voice-b"}
    common = (script, "fake", voice_config, selected_voices)
    first = _script_hash(*common, {"model_id": "model-a"}, 1, 0.4, 0.9)
    second = _script_hash(*common, {"model_id": "model-b"}, 1, 0.4, 0.9)

    assert first != second


def test_provider_selection_uses_configured_existing_provider_name(
    monkeypatch: MonkeyPatch,
) -> None:
    provider = FakeProvider()
    monkeypatch.setattr(
        "nodes.synthesize_audio.GoogleCloudTTSProvider.from_env",
        lambda _env: provider,
    )
    monkeypatch.setattr(
        "nodes.synthesize_audio.ElevenLabsTTSProvider.from_env",
        lambda _env: pytest.fail("unselected provider factory was called"),
    )

    selected = _provider_from_env({"TTS_PROVIDER": "google_cloud_text_to_speech"})

    assert selected is provider


def test_synthesize_normalizes_google_linear16_pcm() -> None:
    pcm = b"\x00\x00" * 220

    normalized = _normalize_provider_audio(pcm, "google_cloud_text_to_speech")

    assert _wav_duration_s(normalized) == pytest.approx(220 / 22050)


@pytest.mark.parametrize("manifest_text", [None, "{invalid json"])
def test_incomplete_cache_regenerates_instead_of_reading_bad_manifest(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    manifest_text: str | None,
) -> None:
    cached_wav = tmp_path / "partial.wav"
    cached_mp3 = tmp_path / "partial.mp3"
    manifest = tmp_path / "missing-manifest.json"
    cached_wav.write_bytes(b"partial cache")
    cached_mp3.write_bytes(b"partial cache")
    if manifest_text is not None:
        manifest.write_text(manifest_text, encoding="utf-8")
    monkeypatch.setattr(
        "tts.synthesize._cache_paths",
        lambda cache_dir, content_hash: (cached_wav, cached_mp3, manifest),
    )
    conversion_calls: list[Path] = []

    def fail_when_reencoding(wav_path: Path, mp3_path: Path) -> None:
        del mp3_path
        conversion_calls.append(wav_path)
        raise RuntimeError("encoder unavailable")

    monkeypatch.setattr("tts.synthesize._convert_to_mp3", fail_when_reencoding)
    provider = FakeProvider()

    with pytest.raises(RuntimeError, match="encoder unavailable"):
        synthesize_script(
            _script(),
            provider,
            cache_dir=tmp_path / "cache",
            output_dir=tmp_path / "output",
        )

    assert len(provider.calls) == 2
    assert len(conversion_calls) == 1


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg is required for real MP3 output")
def test_ffmpeg_output_is_decodable_mp3(tmp_path: Path) -> None:
    from tts.synthesize import _convert_to_mp3

    wav_path = tmp_path / "source.wav"
    mp3_path = tmp_path / "encoded.mp3"
    wav_path.write_bytes(_wav(duration_s=1.0))

    _convert_to_mp3(wav_path, mp3_path)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(mp3_path), "-f", "null", "-"],
        check=True,
        capture_output=True,
    )

    assert mp3_path.is_file()
    assert mp3_path.read_bytes() != wav_path.read_bytes()


def test_provider_from_env_reads_the_documented_tts_api_key() -> None:
    elevenlabs = _provider_from_env({"TTS_PROVIDER": "elevenlabs", "TTS_API_KEY": "key-1"})
    google_env = {"TTS_PROVIDER": "google_cloud_text_to_speech"}
    google = _provider_from_env({**google_env, "TTS_API_KEY": "key-2"})
    google_token = _provider_from_env({**google_env, "TTS_API_KEY": "ya29.token-1"})

    assert isinstance(elevenlabs, ElevenLabsTTSProvider)
    assert elevenlabs._api_key == "key-1"
    assert isinstance(google, GoogleCloudTTSProvider)
    assert google._auth_headers == {"X-Goog-Api-Key": "key-2"}
    assert isinstance(google_token, GoogleCloudTTSProvider)
    assert google_token._auth_headers == {"Authorization": "Bearer ya29.token-1"}
    own_key = {"TTS_PROVIDER": "elevenlabs", "TTS_API_KEY": "x", "ELEVENLABS_API_KEY": "own"}
    chosen = _provider_from_env(own_key)
    assert isinstance(chosen, ElevenLabsTTSProvider) and chosen._api_key == "own"
    with pytest.raises(RuntimeError, match="TTS_API_KEY"):
        _provider_from_env({"TTS_PROVIDER": "elevenlabs"})
    with pytest.raises(RuntimeError, match="TTS_PROVIDER and TTS_API_KEY"):
        _provider_from_env({})


def test_transcribe_align_needs_the_audio_timings_of_the_same_script() -> None:
    state = GenerationState(section_no=1, script=_script(), audio_id=uuid4())
    one_turn = SynthesizedAudio(
        duration_s=0.5,
        sample_rate=8000,
        speakers=["a"],
        turns=[AudioTurn(index=0, speaker_id="a", text="Hello.", start_s=0.0, end_s=0.5)],
    )

    with pytest.raises(ValueError, match=r"state\.audio"):
        transcribe_align(state)
    with pytest.raises(ValueError, match="1 turns but the script has 2"):
        transcribe_align(state.model_copy(update={"audio": one_turn}))


# ---------------------------------------------------------------- node and graph (database)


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


def _sessions(connection: Connection) -> Callable[[], Session]:
    return partial(Session, bind=connection, join_transaction_mode="create_savepoint")


@pytest.fixture
def fake_mp3(monkeypatch: MonkeyPatch) -> None:
    """These tests check timings and storage, not encoding, so they run without ffmpeg."""

    def convert(wav_path: Path, mp3_path: Path) -> None:
        mp3_path.parent.mkdir(parents=True, exist_ok=True)
        mp3_path.write_bytes(b"ID3" + wav_path.read_bytes())

    monkeypatch.setattr("tts.synthesize._convert_to_mp3", convert)


@pytest.mark.usefixtures("fake_mp3")
def test_synthesize_audio_keeps_turn_timings_and_creates_the_audio_row(
    tmp_path: Path, connection: Connection
) -> None:
    sessions = _sessions(connection)
    provider, store = FakeProvider(), FakeStore()
    state = GenerationState(section_no=1, script=_script())

    result = synthesize_audio(
        state,
        session_factory=sessions,
        provider=provider,
        store=store,
        pause_min_s=0.4,
        pause_max_s=0.4,
        cache_dir=tmp_path / "cache",
        output_dir=tmp_path / "output",
    )

    audio = result.audio
    assert result.audio_id is not None and audio is not None
    assert [(turn.index, turn.speaker_id, turn.text) for turn in audio.turns] == [
        (0, "a", "Hello."),
        (1, "b", "Good morning."),
    ]
    first, second = audio.turns
    assert (first.start_s, first.end_s) == pytest.approx((0.0, 0.05))
    assert (second.start_s, second.end_s) == pytest.approx((0.45, 0.5))  # 0.4 s pause
    assert audio.duration_s == pytest.approx(0.5)
    assert (audio.sample_rate, audio.speakers) == (8000, ["a", "b"])
    [(key, payload, content_type)] = store.put_calls
    assert (key, content_type) == (f"audio/{result.audio_id}.mp3", "audio/mpeg")
    assert payload
    with sessions() as session:
        row = session.get(Audio, result.audio_id)
        assert row is not None
        assert (row.storage_key, row.source, row.qa_status) == (key, "tts", "pending")
        assert row.duration_s == pytest.approx(audio.duration_s)
        assert [speaker["id"] for speaker in row.speakers] == ["a", "b"]

    # The next node builds the transcript from the kept timings: no second TTS call.
    calls = len(provider.calls)
    aligned = transcribe_align(result)
    assert len(provider.calls) == calls
    transcript = aligned.transcript
    assert transcript is not None
    assert (transcript.source, transcript.audio_id) == ("script_aligned", result.audio_id)
    assert [(s.start_s, s.end_s, s.speaker, s.text) for s in transcript.segments] == [
        (turn.start_s, turn.end_s, turn.speaker_id, turn.text) for turn in audio.turns
    ]
    assert store_transcript(aligned, session_factory=sessions).transcript == transcript

    # Synthesizing again (same audio_id) replaces the file and updates the same row.
    again = synthesize_audio(
        result,
        session_factory=sessions,
        provider=provider,
        store=store,
        cache_dir=tmp_path / "cache",
    )
    assert again.audio_id == result.audio_id
    assert [call[0] for call in store.put_calls] == [key, key]


@pytest.mark.usefixtures("fake_mp3")
def test_graph_hands_tts_timings_to_the_stored_transcript(
    tmp_path: Path, connection: Connection, monkeypatch: MonkeyPatch
) -> None:
    sessions = _sessions(connection)
    provider, store = FakeProvider(), FakeStore()
    monkeypatch.setattr(_synthesis_node, "_provider_from_env", lambda: provider)
    monkeypatch.setattr(_synthesis_node, "audio_store_from_env", lambda: store)
    monkeypatch.setattr(_synthesis_node, "DEFAULT_CACHE_ROOT", tmp_path / "cache")

    def keep(state: GenerationState) -> GenerationState:
        return state

    def write_script(state: GenerationState) -> GenerationState:
        return state.model_copy(update={"script": _script()})

    graph = build_generation_graph(
        checkpointer=MemorySaver(),
        session_factory=sessions,
        node_overrides={"plan_section": keep, "write_script": write_script, "check_script": keep},
        interrupt_before=["generate_questions"],
    )
    initial = plan_section(GenerationState(section_no=1, topic="Booking a holiday cottage"))
    run_id = create_generation_run(initial, sessions)
    config: RunnableConfig = {"configurable": {"thread_id": str(run_id)}}
    graph.invoke(initial.model_dump(mode="json"), config=config)

    # Read back from the checkpoint, as a resumed run would see it.
    state = GenerationState.model_validate(graph.get_state(config).values)
    assert state.audio is not None and state.audio_id is not None
    assert state.transcript is not None
    assert [segment.end_s for segment in state.transcript.segments] == [
        turn.end_s for turn in state.audio.turns
    ]
    with sessions() as session:
        assert load_transcript(session, state.audio_id) == state.transcript
        assert session.get(Audio, state.audio_id) is not None


def test_audio_setup_problem_names_what_is_missing(monkeypatch: MonkeyPatch) -> None:
    ready = {"TTS_PROVIDER": "elevenlabs", "TTS_API_KEY": "key-1", "AUDIO_STORE": "local"}
    monkeypatch.setattr(_synthesis_node.shutil, "which", lambda _name: "/usr/bin/ffmpeg")

    assert audio_setup_problem(ready) is None
    assert "TTS_PROVIDER and TTS_API_KEY" in (audio_setup_problem({}) or "")
    assert "AUDIO_STORE" in (audio_setup_problem({**ready, "AUDIO_STORE": "ftp"}) or "")
    monkeypatch.setattr(_synthesis_node.shutil, "which", lambda _name: None)
    assert "ffmpeg" in (audio_setup_problem(ready) or "")


def test_cli_checks_audio_setup_before_any_real_run(
    monkeypatch: MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import cli

    def unexpected() -> None:
        raise AssertionError("no database or LLM work may start")

    monkeypatch.setattr(cli, "audio_setup_problem", lambda: "No TTS provider is configured")
    monkeypatch.setattr(cli, "voice_setup_problem", lambda _accents: unexpected())
    monkeypatch.setattr(cli, "database_engine", unexpected)

    for argv in (["section", "--number", "1"], ["resume", str(uuid4())], ["batch", "--tests", "1"]):
        assert cli.main(argv) == 2
        assert "No TTS provider is configured" in capsys.readouterr().err


def _google_voices(accent: str, genders: Sequence[str] = ("FEMALE", "MALE")) -> list[VoiceInfo]:
    return [
        VoiceInfo(f"{accent}-{family}-{gender[0]}{number}", "", (accent,), gender=gender)
        for family in ("Chirp3-HD", "Neural2", "Standard", "Studio")
        for gender in genders
        for number in (1, 2)
    ]


def test_google_speakers_get_voices_of_the_preferred_family() -> None:
    provider = FakeProvider()
    provider.name = "google_cloud_text_to_speech"
    # Google also lists bare names that only work with an extra model name.
    bare = VoiceInfo("Achernar", "", ("en-GB",), gender="FEMALE")
    speaker = Speaker(id="Nora", accent="british", gender="female")

    provider.voices = [bare, *_google_voices("en-GB")]
    chosen = {select_voice(speaker, provider, seed=seed).voice_id for seed in range(20)}
    assert chosen == {"en-GB-Chirp3-HD-F1", "en-GB-Chirp3-HD-F2"}

    provider.voices = [v for v in provider.voices if "Chirp3" not in v.id]
    assert "Neural2" in select_voice(speaker, provider).voice_id

    provider.voices = [bare]
    with pytest.raises(ValueError, match="No available voice"):
        select_voice(speaker, provider)


def test_voice_setup_problem_names_the_missing_voices_or_a_refused_key() -> None:
    provider = FakeProvider()
    provider.name = "google_cloud_text_to_speech"
    provider.voices = _google_voices("en-GB") + _google_voices("en-AU", ["MALE"])

    assert voice_setup_problem(["british"], provider=provider) is None
    problem = voice_setup_problem(["british", "australian"], provider=provider) or ""
    assert "australian female (0 of 2)" in problem
    assert "british" not in problem and "australian male" not in problem

    class RefusedKey(FakeProvider):
        def list_voices(self) -> list[VoiceInfo]:
            raise TTSProviderError("ElevenLabs returned HTTP 401")

    assert "HTTP 401 when listing voices; check TTS_API_KEY" in (
        voice_setup_problem(["british"], provider=RefusedKey()) or ""
    )


def test_cli_checks_voices_before_any_llm_work(
    monkeypatch: MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import cli

    def unexpected() -> None:
        raise AssertionError("no database or LLM work may start")

    accents: list[Sequence[str]] = []

    def check(asked: Sequence[str]) -> str:
        accents.append(asked)
        return "too few voices"

    monkeypatch.setattr(cli, "audio_setup_problem", lambda: None)
    monkeypatch.setattr(cli, "voice_setup_problem", check)
    monkeypatch.setattr(cli, "database_engine", unexpected)

    for argv in (["section", "--number", "1"], ["batch", "--tests", "1"]):
        assert cli.main(argv) == 2
        assert "too few voices" in capsys.readouterr().err
    assert accents == [["british", "australian", "north_american"]] * 2
