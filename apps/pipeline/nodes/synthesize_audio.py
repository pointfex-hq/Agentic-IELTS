"""LangGraph node for synthesizing and storing section audio."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol, Self
from uuid import UUID, uuid4

from models import Script
from tts.base import ElevenLabsTTSProvider, GoogleCloudTTSProvider, TTSProvider
from tts.synthesize import AudioArtifact, synthesize_script

from listening_core.audio_store import AudioStore, audio_key, audio_store_from_env


class SynthesisState(Protocol):
    """The GenerationState fields used by the synthesis node."""

    @property
    def script(self) -> Script | None: ...

    @property
    def audio_id(self) -> UUID | None: ...

    def model_copy(
        self,
        *,
        update: Mapping[str, Any] | None = None,
        deep: bool = False,
    ) -> Self: ...


def _provider_from_env(env: Mapping[str, str] | None = None) -> TTSProvider:
    source = os.environ if env is None else env
    configured_provider = source.get("TTS_PROVIDER", "").strip()
    if configured_provider == ElevenLabsTTSProvider.name:
        provider = ElevenLabsTTSProvider.from_env(source)
        if provider is None:
            raise RuntimeError("ELEVENLABS_API_KEY is required for TTS_PROVIDER=elevenlabs")
        return provider
    if configured_provider == GoogleCloudTTSProvider.name:
        provider = GoogleCloudTTSProvider.from_env(source)
        if provider is None:
            raise RuntimeError(
                "GOOGLE_CLOUD_ACCESS_TOKEN is required for TTS_PROVIDER=google_cloud_text_to_speech"
            )
        return provider
    if configured_provider:
        supported = (
            ElevenLabsTTSProvider.name,
            GoogleCloudTTSProvider.name,
        )
        raise ValueError(
            f"Unsupported TTS_PROVIDER {configured_provider!r}; "
            f"expected one of {', '.join(supported)}"
        )

    elevenlabs = ElevenLabsTTSProvider.from_env(source)
    if elevenlabs is not None:
        return elevenlabs
    google = GoogleCloudTTSProvider.from_env(source)
    if google is not None:
        return google
    raise RuntimeError(
        "No TTS provider credentials are configured "
        "(ELEVENLABS_API_KEY or GOOGLE_CLOUD_ACCESS_TOKEN)"
    )


def synthesize_audio[StateT: SynthesisState](
    state: StateT,
    *,
    provider: TTSProvider | None = None,
    store: AudioStore | None = None,
    seed: int = 0,
    pause_min_s: float = 0.4,
    pause_max_s: float = 0.9,
    voice_config: Mapping[str, object] | Path | str | None = None,
    cache_dir: Path | str | None = None,
    output_dir: Path | str | None = None,
) -> StateT:
    """Synthesize state.script and store it using the L-10 AudioStore contract."""
    script = state.script
    if script is None:
        raise ValueError("synthesize_audio needs state.script")

    selected_provider = provider or _provider_from_env()
    selected_store = store or audio_store_from_env()
    kwargs: dict[str, object] = {
        "seed": seed,
        "pause_min_s": pause_min_s,
        "pause_max_s": pause_max_s,
        "voice_config": voice_config,
    }
    if cache_dir is not None:
        kwargs["cache_dir"] = cache_dir
    if output_dir is not None:
        kwargs["output_dir"] = output_dir

    artifact: AudioArtifact = synthesize_script(
        script,
        selected_provider,
        **kwargs,
    )
    audio_id = state.audio_id or uuid4()
    selected_store.put(
        audio_key(audio_id),
        artifact.path,
        content_type="audio/mpeg",
    )
    return state.model_copy(update={"audio_id": audio_id})
