"""Pipeline node 4: synthesize the section audio, store it and keep its timings (§9)."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Collection, Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any, Protocol, Self
from uuid import UUID, uuid4

from models import Script
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from tts.base import (
    GOOGLE_OAUTH_TOKEN_PREFIX,
    ElevenLabsTTSProvider,
    GoogleCloudTTSProvider,
    TTSProvider,
    TTSProviderError,
)
from tts.synthesize import (
    DEFAULT_CACHE_ROOT,
    AudioArtifact,
    missing_voices,
    synthesize_script,
)

from listening_core.audio_store import AudioStore, audio_key, audio_store_from_env
from listening_core.db.models import Audio


class AudioTurn(BaseModel):
    """One script turn and where it is in the audio file."""

    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=0)
    speaker_id: str
    text: str
    start_s: float = Field(ge=0)
    end_s: float = Field(ge=0)


class SynthesizedAudio(BaseModel):
    """The TTS result kept in ``GenerationState.audio``: the artifact without its local paths.

    ``transcribe_align`` builds the ``script_aligned`` transcript from ``turns``, so it never
    calls TTS again. The file itself is in the AudioStore under ``audio_key(audio_id)``.
    """

    model_config = ConfigDict(extra="forbid")

    duration_s: float = Field(gt=0)
    sample_rate: int = Field(gt=0)
    speakers: list[str]  # speaker IDs in order of first turn
    turns: list[AudioTurn]

    @classmethod
    def from_artifact(cls, artifact: AudioArtifact) -> SynthesizedAudio:
        return cls(
            duration_s=artifact.duration_s,
            sample_rate=artifact.sample_rate,
            speakers=list(artifact.speakers),
            turns=[AudioTurn(**asdict(turn)) for turn in artifact.turns],
        )


class SynthesisState(Protocol):
    """The GenerationState fields used by the synthesis node."""

    @property
    def script(self) -> Script | None: ...

    @property
    def audio_id(self) -> UUID | None: ...

    @property
    def audio(self) -> SynthesizedAudio | None: ...

    def model_copy(
        self,
        *,
        update: Mapping[str, Any] | None = None,
        deep: bool = False,
    ) -> Self: ...


# MASTER_CONTEXT §13 names the key TTS_API_KEY; each provider also reads its own variable.
_PROVIDER_KEYS = {
    ElevenLabsTTSProvider.name: "ELEVENLABS_API_KEY",
    GoogleCloudTTSProvider.name: "GOOGLE_CLOUD_ACCESS_TOKEN",
}


def _provider_from_env(env: Mapping[str, str] | None = None) -> TTSProvider:
    source = os.environ if env is None else env
    configured_provider = source.get("TTS_PROVIDER", "").strip()
    if configured_provider:
        key_name = _PROVIDER_KEYS.get(configured_provider)
        if key_name is None:
            raise ValueError(
                f"Unsupported TTS_PROVIDER {configured_provider!r}; "
                f"expected one of {', '.join(_PROVIDER_KEYS)}"
            )
        values = dict(source)
        shared_key = values.get("TTS_API_KEY", "").strip()
        is_google = configured_provider == GoogleCloudTTSProvider.name
        if shared_key and not values.get(key_name, "").strip():
            if is_google and not shared_key.startswith(GOOGLE_OAUTH_TOKEN_PREFIX):
                return GoogleCloudTTSProvider(api_key=shared_key)
            values[key_name] = shared_key
        provider: TTSProvider | None
        if is_google:
            provider = GoogleCloudTTSProvider.from_env(values)
        else:
            provider = ElevenLabsTTSProvider.from_env(values)
        if provider is None:
            raise RuntimeError(
                f"Set TTS_API_KEY (or {key_name}) for TTS_PROVIDER={configured_provider}"
            )
        return provider

    elevenlabs = ElevenLabsTTSProvider.from_env(source)
    if elevenlabs is not None:
        return elevenlabs
    google = GoogleCloudTTSProvider.from_env(source)
    if google is not None:
        return google
    raise RuntimeError(
        "No TTS provider is configured: set TTS_PROVIDER and TTS_API_KEY "
        "(or ELEVENLABS_API_KEY or GOOGLE_CLOUD_ACCESS_TOKEN)"
    )


def audio_setup_problem(env: Mapping[str, str] | None = None) -> str | None:
    """Say why ``synthesize_audio`` would fail before making any audio, or return None.

    The CLI checks this before a real run, so a missing TTS key, audio store or ffmpeg is
    reported before an LLM has been paid to write the script. Nothing is called remotely.
    """
    try:
        _provider_from_env(env)
        audio_store_from_env(env)
    except (RuntimeError, ValueError) as exc:
        return str(exc)
    if shutil.which("ffmpeg") is None:
        return "MP3 export needs ffmpeg on PATH"
    return None


def voice_setup_problem(
    accents: Collection[str], *, provider: TTSProvider | None = None
) -> str | None:
    """Say which voices the TTS account lacks for ``accents``, or return None.

    This asks the provider for its voices, so it also finds a wrong key. Call it after
    :func:`audio_setup_problem` and before an LLM has been paid to write a script.
    """
    selected = provider or _provider_from_env()
    try:
        missing = missing_voices(selected, accents)
    except TTSProviderError as exc:
        return f"{exc} when listing voices; check TTS_API_KEY"
    if missing:
        return f"{selected.name} has too few voices: {'; '.join(missing)}"
    return None


def synthesize_audio[StateT: SynthesisState](
    state: StateT,
    *,
    session_factory: Callable[[], Session],
    provider: TTSProvider | None = None,
    store: AudioStore | None = None,
    seed: int = 0,
    pause_min_s: float = 0.4,
    pause_max_s: float = 0.9,
    voice_config: Mapping[str, object] | Path | str | None = None,
    cache_dir: Path | str | None = None,
    output_dir: Path | str | None = None,
) -> StateT:
    """Synthesize ``state.script``, store the MP3 and its ``audios`` row, keep the timings.

    Sets ``state.audio_id`` (the ``audios`` row, as ``sections.audio_id`` and the transcript
    need) and ``state.audio`` (duration and per-turn timings for ``transcribe_align``).
    """
    script = state.script
    if script is None:
        raise ValueError("synthesize_audio needs state.script")

    selected_provider = provider or _provider_from_env()
    selected_store = store or audio_store_from_env()
    artifact: AudioArtifact = synthesize_script(
        script,
        selected_provider,
        seed=seed,
        pause_min_s=pause_min_s,
        pause_max_s=pause_max_s,
        voice_config=voice_config,
        cache_dir=DEFAULT_CACHE_ROOT if cache_dir is None else cache_dir,
        output_dir=output_dir,
    )
    audio = SynthesizedAudio.from_artifact(artifact)
    audio_id = state.audio_id or uuid4()
    key = audio_key(audio_id)
    # The file first, then its row (as the admin upload does): a failed insert leaves an
    # unused file, never a row that points at missing audio.
    selected_store.put(key, artifact.path, content_type="audio/mpeg")
    with session_factory() as session, session.begin():
        record = session.get(Audio, audio_id)
        if record is None:
            record = Audio(id=audio_id)
            session.add(record)
        record.storage_key = key
        record.duration_s = audio.duration_s
        record.source = "tts"
        record.speakers = [speaker.model_dump(mode="json") for speaker in script.speakers]
        # New audio needs a new loudness check (L-12).
        record.loudness_lufs = None
        record.qa_status = "pending"
        record.qa_report = None
    return state.model_copy(update={"audio_id": audio_id, "audio": audio})
