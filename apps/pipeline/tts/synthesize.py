"""Multi-speaker TTS synthesis with deterministic voices and per-turn timing."""

from __future__ import annotations

import hashlib
import json
import random
import re
import subprocess
import tempfile
import time
import wave
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
from models import Script, Speaker

from .base import TTSProvider, TTSProviderError, VoiceInfo


@dataclass(frozen=True)
class TimedTurn:
    index: int
    speaker_id: str
    text: str
    start_s: float
    end_s: float


@dataclass(frozen=True)
class AudioArtifact:
    path: Path
    wav_path: Path
    duration_s: float
    sample_rate: int
    speakers: list[str]
    turns: list[TimedTurn]


@dataclass(frozen=True)
class VoiceSelection:
    speaker_id: str
    accent: str
    gender: str
    voice_id: str


DEFAULT_PAUSE_MIN_S = 0.4
DEFAULT_PAUSE_MAX_S = 0.9
DEFAULT_CACHE_ROOT = Path(tempfile.gettempdir()) / "agentic-ielts-tts"
DEFAULT_VOICES_FILE = Path(__file__).with_name("voices.yaml")
TRANSIENT_HTTP_STATUS = frozenset({429, 500, 502, 503, 504})
_HTTP_STATUS_PATTERN = re.compile(r"\bHTTP\s+(\d{3})\b", re.IGNORECASE)
MAX_PROVIDER_RETRIES = 3
GENDERS = ("female", "male")
# Two speakers of one section may share a gender, and each needs a voice of their own.
MIN_VOICES_PER_GENDER = 2


def _normalize_profile(value: str) -> str:
    return value.strip().lower().replace("-", "_").replace(" ", "_")


def _load_voice_config(
    voice_config: Mapping[str, object] | Path | str | None = None,
) -> Mapping[str, object]:
    if isinstance(voice_config, Mapping):
        return voice_config

    path = Path(voice_config) if isinstance(voice_config, (Path, str)) else DEFAULT_VOICES_FILE
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"Voice configuration not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Voice configuration must be JSON-compatible YAML: {path}") from exc
    if not isinstance(payload, dict):
        raise ValueError("Voice configuration must contain a top-level provider mapping")
    return payload


def _voice_candidates(
    config: Mapping[str, object],
    voices: Sequence[VoiceInfo],
    accent: str,
    gender: str,
    *,
    provider_name: str = "",
) -> list[VoiceInfo]:
    profiles = config.get("accents")
    profile = profiles.get(accent) if isinstance(profiles, Mapping) else None
    if not isinstance(profile, Mapping):
        raise ValueError(f"No voice profile configured for accent {accent!r}")

    raw_codes = profile.get("language_codes", [])
    raw_labels = profile.get("labels", [])
    if not isinstance(raw_codes, Sequence) or isinstance(raw_codes, (str, bytes)):
        raise ValueError(f"Invalid language codes for accent {accent!r}")
    if not isinstance(raw_labels, Sequence) or isinstance(raw_labels, (str, bytes)):
        raise ValueError(f"Invalid labels for accent {accent!r}")

    language_codes = {_normalize_profile(code) for code in raw_codes if isinstance(code, str)}
    labels = {_normalize_profile(label) for label in raw_labels if isinstance(label, str)}
    candidates: list[VoiceInfo] = []
    for voice in voices:
        voice_gender = _normalize_profile(voice.gender) if voice.gender else ""
        if voice_gender and voice_gender != gender:
            continue
        voice_accent = _normalize_profile(voice.accent) if voice.accent else ""
        voice_languages = {_normalize_profile(code) for code in voice.language_codes}
        if voice_accent in labels or voice_languages.intersection(language_codes):
            candidates.append(voice)
    return _preferred_family(config, provider_name, candidates)


def _preferred_family(
    config: Mapping[str, object], provider_name: str, candidates: list[VoiceInfo]
) -> list[VoiceInfo]:
    """Keep the first configured voice family that has a candidate.

    Google lists every family together. Without this, speakers of one section could mix a
    natural voice with a basic one, or get a voice that needs an extra model name.
    """
    providers = config.get("providers")
    settings = providers.get(provider_name) if isinstance(providers, Mapping) else None
    if settings is None:
        return candidates
    families = settings.get("voice_families") if isinstance(settings, Mapping) else None
    if not isinstance(families, Sequence) or isinstance(families, (str, bytes)) or not families:
        raise ValueError(f"Invalid voice families for provider {provider_name!r}")
    for family in families:
        matching = [voice for voice in candidates if str(family) in voice.id]
        if matching:
            return matching
    return []


def missing_voices(
    provider: TTSProvider,
    accents: Iterable[str],
    *,
    voice_config: Mapping[str, object] | Path | str | None = None,
) -> list[str]:
    """Describe each accent and gender the provider has too few voices for."""
    config = _load_voice_config(voice_config)
    voices = _retry_list_voices(provider)
    missing = []
    for accent in sorted({_normalize_profile(accent) for accent in accents}):
        for gender in GENDERS:
            found = len(
                _voice_candidates(config, voices, accent, gender, provider_name=provider.name)
            )
            if found < MIN_VOICES_PER_GENDER:
                missing.append(f"{accent} {gender} ({found} of {MIN_VOICES_PER_GENDER})")
    return missing


def _is_transient_provider_error(error: TTSProviderError) -> bool:
    cause: BaseException | None = error.__cause__
    while cause is not None:
        if isinstance(cause, (httpx.TimeoutException, httpx.TransportError)):
            return True
        cause = cause.__cause__

    status_match = _HTTP_STATUS_PATTERN.search(str(error))
    return status_match is not None and int(status_match.group(1)) in TRANSIENT_HTTP_STATUS


def select_voice(
    speaker: Speaker,
    provider: TTSProvider,
    *,
    seed: int = 0,
    voice_config: Mapping[str, object] | Path | str | None = None,
) -> VoiceSelection:
    """Select an explicit, mapped, or deterministically seeded fallback voice."""
    accent = _normalize_profile(speaker.accent)
    gender = _normalize_profile(speaker.gender)
    available_voices = _retry_list_voices(provider)
    available = {voice.id for voice in available_voices}
    if speaker.voice_id:
        if speaker.voice_id not in available:
            raise ValueError(
                f"Voice {speaker.voice_id!r} for speaker {speaker.id!r} "
                f"is not available from provider {provider.name!r}"
            )
        voice_id = speaker.voice_id
    else:
        config = _load_voice_config(voice_config)
        candidates = _voice_candidates(
            config,
            available_voices,
            accent,
            gender,
            provider_name=provider.name,
        )
        if not candidates:
            raise ValueError(
                f"No available voice matches speaker {speaker.id!r} "
                f"(accent={speaker.accent!r}, gender={speaker.gender!r}, "
                f"provider={provider.name!r})"
            )
        chooser = random.Random(f"{seed}:{speaker.id}:{provider.name}")
        voice_id = chooser.choice(sorted(voice.id for voice in candidates))
    return VoiceSelection(
        speaker_id=speaker.id,
        accent=accent,
        gender=gender,
        voice_id=voice_id,
    )


def _voice_map(
    script: Script,
    provider: TTSProvider,
    *,
    seed: int,
    voice_config: Mapping[str, object] | Path | str | None,
    retry_delay_s: float = 0.25,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, VoiceSelection]:
    config = _load_voice_config(voice_config)
    available_voices = _retry_list_voices(
        provider,
        retry_delay_s=retry_delay_s,
        sleep=sleep,
    )
    available_ids = {voice.id for voice in available_voices}
    speaker_candidates: list[tuple[Speaker, list[str]]] = []
    for speaker in script.speakers:
        accent = _normalize_profile(speaker.accent)
        gender = _normalize_profile(speaker.gender)
        if speaker.voice_id:
            if speaker.voice_id not in available_ids:
                raise ValueError(
                    f"Voice {speaker.voice_id!r} for speaker {speaker.id!r} "
                    f"is not available from provider {provider.name!r}"
                )
            candidates = [speaker.voice_id]
        else:
            candidates = [
                voice.id
                for voice in _voice_candidates(
                    config, available_voices, accent, gender, provider_name=provider.name
                )
            ]
        candidate_ids = sorted(set(candidates))
        if not candidate_ids:
            raise ValueError(
                f"No available voice for speaker {speaker.id!r} "
                f"(accent={speaker.accent!r}, gender={speaker.gender!r})"
            )
        chooser = random.Random(f"{seed}:{speaker.id}:{provider.name}")
        chooser.shuffle(candidate_ids)
        speaker_candidates.append((speaker, candidate_ids))

    voice_owners: dict[str, str] = {}
    assigned_voices: dict[str, str] = {}
    ordered_speakers = sorted(
        speaker_candidates,
        key=lambda item: (len(item[1]), item[0].id),
    )

    def assign_voice(speaker_id: str, seen_voice_ids: set[str]) -> bool:
        for voice_id in candidates_by_speaker[speaker_id]:
            if voice_id in seen_voice_ids:
                continue
            seen_voice_ids.add(voice_id)
            owner = voice_owners.get(voice_id)
            if owner is None or assign_voice(owner, seen_voice_ids):
                voice_owners[voice_id] = speaker_id
                assigned_voices[speaker_id] = voice_id
                return True
        return False

    candidates_by_speaker = {speaker.id: candidates for speaker, candidates in speaker_candidates}
    for speaker, _ in ordered_speakers:
        if not assign_voice(speaker.id, set()):
            raise ValueError(
                f"No distinct available voice for speaker {speaker.id!r} "
                f"(accent={speaker.accent!r}, gender={speaker.gender!r})"
            )

    selections: dict[str, VoiceSelection] = {}
    for speaker, _ in speaker_candidates:
        selections[speaker.id] = VoiceSelection(
            speaker_id=speaker.id,
            accent=_normalize_profile(speaker.accent),
            gender=_normalize_profile(speaker.gender),
            voice_id=assigned_voices[speaker.id],
        )
    return selections


def _retry_provider_call[ResultT](
    operation: Callable[[], ResultT],
    *,
    max_retries: int = MAX_PROVIDER_RETRIES,
    retry_delay_s: float = 0.25,
    sleep: Callable[[float], None] = time.sleep,
    operation_name: str,
) -> ResultT:
    if max_retries < 0:
        raise ValueError("max_retries must not be negative")
    if retry_delay_s < 0:
        raise ValueError("retry_delay_s must not be negative")

    for attempt in range(max_retries + 1):
        try:
            return operation()
        except TTSProviderError as exc:
            if not _is_transient_provider_error(exc):
                raise
            if attempt >= max_retries:
                raise
            sleep(retry_delay_s * (2**attempt))
    raise RuntimeError(f"{operation_name} failed without a provider response")


def _retry_synthesize(
    provider: TTSProvider,
    text: str,
    voice: str,
    *,
    max_retries: int = MAX_PROVIDER_RETRIES,
    retry_delay_s: float = 0.25,
    sleep: Callable[[float], None] = time.sleep,
    opts: Mapping[str, object] | None = None,
) -> bytes:
    return _retry_provider_call(
        lambda: provider.synthesize(text, voice, **dict(opts or {})),
        max_retries=max_retries,
        retry_delay_s=retry_delay_s,
        sleep=sleep,
        operation_name="TTS synthesis",
    )


def _retry_list_voices(
    provider: TTSProvider,
    *,
    max_retries: int = MAX_PROVIDER_RETRIES,
    retry_delay_s: float = 0.25,
    sleep: Callable[[float], None] = time.sleep,
) -> list[VoiceInfo]:
    return _retry_provider_call(
        provider.list_voices,
        max_retries=max_retries,
        retry_delay_s=retry_delay_s,
        sleep=sleep,
        operation_name="TTS voice listing",
    )


def _read_wav(audio: bytes) -> tuple[int, int, int, int, bytes]:
    try:
        with wave.open(BytesIO(audio), "rb") as wav_file:
            params = wav_file.getparams()
            frames = wav_file.readframes(wav_file.getnframes())
    except (wave.Error, EOFError) as exc:
        raise ValueError("TTS response is not a readable WAV file") from exc
    return (
        params.nchannels,
        params.sampwidth,
        params.framerate,
        params.nframes,
        frames,
    )


def _normalize_provider_audio(audio: bytes, provider_name: str) -> bytes:
    """Normalize provider WAV or Google LINEAR16 PCM into a WAV clip."""
    try:
        _read_wav(audio)
        return audio
    except ValueError:
        pass

    if provider_name != "google_cloud_text_to_speech":
        raise ValueError("TTS response is not a readable WAV file")
    if not audio or len(audio) % 2:
        raise ValueError("Google Cloud TTS returned invalid LINEAR16 PCM")

    output = BytesIO()
    with wave.open(output, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(22050)
        wav_file.writeframes(audio)
    return output.getvalue()


def _combine_wav_turns(
    clips: Sequence[tuple[bytes, float, str, str]],
    pauses_s: Sequence[float],
) -> tuple[bytes, int, list[TimedTurn], float]:
    if not clips:
        raise ValueError("At least one synthesized turn is required")

    parsed: list[tuple[tuple[int, int, int, int, str, str], bytes]] = []
    for audio, _, _, _ in clips:
        try:
            with wave.open(BytesIO(audio), "rb") as wav_file:
                params = wav_file.getparams()
                frames = wav_file.readframes(wav_file.getnframes())
        except (wave.Error, EOFError) as exc:
            raise ValueError("TTS response is not a readable WAV file") from exc
        parsed.append(
            (
                (
                    params.nchannels,
                    params.sampwidth,
                    params.framerate,
                    params.nframes,
                    params.comptype,
                    params.compname,
                ),
                frames,
            )
        )

    first = parsed[0][0]
    if any(
        (
            item[0][0],
            item[0][1],
            item[0][2],
            item[0][4],
            item[0][5],
        )
        != (
            first[0],
            first[1],
            first[2],
            first[4],
            first[5],
        )
        for item in parsed[1:]
    ):
        raise ValueError("TTS turns use incompatible WAV formats")

    channels, sample_width, sample_rate = first[0], first[1], first[2]
    silence_value = b"\x80" if sample_width == 1 else b"\x00"
    output = BytesIO()
    elapsed_s = 0.0
    timed_turns: list[TimedTurn] = []
    with wave.open(output, "wb") as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(sample_width)
        wav_file.setframerate(sample_rate)
        for index, ((_, frames), (_, clip_duration_s, _, _)) in enumerate(
            zip(parsed, clips, strict=True)
        ):
            start_s = elapsed_s
            wav_file.writeframes(frames)
            elapsed_s += clip_duration_s
            timed_turns.append(
                TimedTurn(
                    index=index,
                    speaker_id=clips[index][2] if len(clips[index]) > 2 else "",
                    text=clips[index][3] if len(clips[index]) > 3 else "",
                    start_s=start_s,
                    end_s=elapsed_s,
                )
            )
            if index < len(pauses_s):
                pause_s = pauses_s[index]
                pause_frames = round(sample_rate * pause_s)
                wav_file.writeframes(silence_value * (sample_width * pause_frames * channels))
                elapsed_s += pause_frames / sample_rate

    return output.getvalue(), sample_rate, timed_turns, elapsed_s


def _wav_duration_s(audio: bytes) -> float:
    try:
        with wave.open(BytesIO(audio), "rb") as wav_file:
            rate = wav_file.getframerate()
            if rate <= 0:
                raise ValueError("WAV sample rate must be greater than zero")
            return wav_file.getnframes() / rate
    except (wave.Error, EOFError) as exc:
        raise ValueError("TTS response is not a readable WAV file") from exc


def _convert_to_mp3(wav_path: Path, mp3_path: Path) -> None:
    mp3_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-i",
                str(wav_path),
                "-codec:a",
                "libmp3lame",
                "-q:a",
                "2",
                str(mp3_path),
            ],
            check=True,
            capture_output=True,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("MP3 output requires ffmpeg; it is not available on PATH") from exc
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"ffmpeg failed to export MP3: {detail}") from exc


def _script_hash(
    script: Script,
    provider_name: str,
    voice_config: Mapping[str, object],
    selected_voices: Mapping[str, str],
    provider_options: Mapping[str, object],
    seed: int,
    pause_min_s: float,
    pause_max_s: float,
) -> str:
    payload = {
        "script": script.model_dump(mode="json"),
        "provider": provider_name,
        "voices": voice_config,
        "selected_voices": selected_voices,
        "provider_options": dict(provider_options),
        "seed": seed,
        "pause_min_s": pause_min_s,
        "pause_max_s": pause_max_s,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _cache_paths(cache_dir: Path, content_hash: str) -> tuple[Path, Path, Path]:
    root = cache_dir / content_hash
    return root / "audio.wav", root / "audio.mp3", root / "manifest.json"


def _request_cache_path(cache_dir: Path, request_hash: str) -> Path:
    return cache_dir / "requests" / f"{request_hash}.json"


def _load_request_cache(
    path: Path,
    request_hash: str,
    speaker_ids: set[str],
) -> tuple[str, dict[str, str]] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(payload, dict) or payload.get("request_hash") != request_hash:
        return None
    content_hash = payload.get("content_hash")
    selected_voices = payload.get("selected_voices")
    if (
        not isinstance(content_hash, str)
        or not isinstance(selected_voices, dict)
        or set(selected_voices) != speaker_ids
        or any(
            not isinstance(speaker_id, str) or not isinstance(voice_id, str)
            for speaker_id, voice_id in selected_voices.items()
        )
    ):
        return None
    return content_hash, selected_voices


def _write_request_cache(
    path: Path,
    request_hash: str,
    content_hash: str,
    selected_voices: Mapping[str, str],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "request_hash": request_hash,
                "content_hash": content_hash,
                "selected_voices": dict(selected_voices),
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )


def _load_cached_artifact(
    cached_wav: Path,
    cached_mp3: Path,
    manifest: Path,
) -> AudioArtifact | None:
    if not (cached_wav.is_file() and cached_mp3.is_file() and manifest.is_file()):
        return None
    try:
        manifest_payload = json.loads(manifest.read_text(encoding="utf-8"))
        return AudioArtifact(
            path=cached_mp3,
            wav_path=cached_wav,
            duration_s=float(manifest_payload["duration_s"]),
            sample_rate=int(manifest_payload["sample_rate"]),
            speakers=list(manifest_payload["speakers"]),
            turns=[TimedTurn(**turn) for turn in manifest_payload["turns"]],
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _artifact_for_output_dir(
    artifact: AudioArtifact,
    cached_wav: Path,
    cached_mp3: Path,
    output_dir: Path | str | None,
    content_hash: str,
) -> AudioArtifact:
    if output_dir is None:
        return artifact
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    wav_path = destination / f"{content_hash}.wav"
    mp3_path = destination / f"{content_hash}.mp3"
    wav_path.write_bytes(cached_wav.read_bytes())
    mp3_path.write_bytes(cached_mp3.read_bytes())
    return AudioArtifact(
        path=mp3_path,
        wav_path=wav_path,
        duration_s=artifact.duration_s,
        sample_rate=artifact.sample_rate,
        speakers=artifact.speakers,
        turns=artifact.turns,
    )


def _seeded_pauses(seed: int, pause_min_s: float, pause_max_s: float, count: int) -> list[float]:
    chooser = random.Random(f"{seed}:pauses")
    return [chooser.uniform(pause_min_s, pause_max_s) for _ in range(count)]


def synthesize_script(
    script: Script,
    provider: TTSProvider,
    *,
    seed: int = 0,
    pause_min_s: float = DEFAULT_PAUSE_MIN_S,
    pause_max_s: float = DEFAULT_PAUSE_MAX_S,
    voice_config: Mapping[str, object] | Path | str | None = None,
    cache_dir: Path | str = DEFAULT_CACHE_ROOT,
    output_dir: Path | str | None = None,
    retry_delay_s: float = 0.25,
    sleep: Callable[[float], None] = time.sleep,
    provider_options: Mapping[str, object] | None = None,
) -> AudioArtifact:
    """Synthesize a Script into a cached WAV master and MP3 output."""
    if not script.turns:
        raise ValueError("Script must contain at least one turn")
    if pause_min_s < 0 or pause_max_s < pause_min_s:
        raise ValueError("Pauses must satisfy 0 <= pause_min_s <= pause_max_s")

    config = _load_voice_config(voice_config)
    options = provider_options or {}
    cache_root = Path(cache_dir)
    request_hash = _script_hash(
        script,
        provider.name,
        config,
        {},
        options,
        seed,
        pause_min_s,
        pause_max_s,
    )
    request_path = _request_cache_path(cache_root, request_hash)
    cached_request = _load_request_cache(
        request_path,
        request_hash,
        {speaker.id for speaker in script.speakers},
    )
    if cached_request is not None:
        cached_content_hash, cached_voice_ids = cached_request
        expected_content_hash = _script_hash(
            script,
            provider.name,
            config,
            cached_voice_ids,
            options,
            seed,
            pause_min_s,
            pause_max_s,
        )
        if cached_content_hash == expected_content_hash:
            cached_wav, cached_mp3, manifest = _cache_paths(
                cache_root,
                cached_content_hash,
            )
            cached_artifact = _load_cached_artifact(cached_wav, cached_mp3, manifest)
            if cached_artifact is not None:
                return _artifact_for_output_dir(
                    cached_artifact,
                    cached_wav,
                    cached_mp3,
                    output_dir,
                    cached_content_hash,
                )

    voice_map = _voice_map(
        script,
        provider,
        seed=seed,
        voice_config=config,
        retry_delay_s=retry_delay_s,
        sleep=sleep,
    )
    speaker_ids = list(dict.fromkeys(turn.speaker_id for turn in script.turns))
    for speaker_id in speaker_ids:
        if speaker_id not in voice_map:
            raise ValueError(f"Script references unknown speaker ID: {speaker_id!r}")

    content_hash = _script_hash(
        script,
        provider.name,
        config,
        {speaker_id: selection.voice_id for speaker_id, selection in voice_map.items()},
        options,
        seed,
        pause_min_s,
        pause_max_s,
    )
    cached_wav, cached_mp3, manifest = _cache_paths(cache_root, content_hash)

    artifact = _load_cached_artifact(cached_wav, cached_mp3, manifest)
    if artifact is not None:
        selected_voice_ids = {
            speaker_id: selection.voice_id for speaker_id, selection in voice_map.items()
        }
        _write_request_cache(
            request_path,
            request_hash,
            content_hash,
            selected_voice_ids,
        )
        return _artifact_for_output_dir(
            artifact,
            cached_wav,
            cached_mp3,
            output_dir,
            content_hash,
        )

    pauses = _seeded_pauses(seed, pause_min_s, pause_max_s, len(script.turns) - 1)

    clips: list[tuple[bytes, float, str, str]] = []
    for turn in script.turns:
        selection = voice_map[turn.speaker_id]
        audio = _retry_synthesize(
            provider,
            turn.text,
            selection.voice_id,
            retry_delay_s=retry_delay_s,
            sleep=sleep,
            opts=options,
        )
        audio = _normalize_provider_audio(audio, provider.name)
        duration_s = _wav_duration_s(audio)
        clips.append((audio, duration_s, turn.speaker_id, turn.text))

    wav_bytes, sample_rate, timed_turns, measured_duration_s = _combine_wav_turns(
        clips,
        pauses,
    )
    timed_turns = [
        TimedTurn(
            index=index,
            speaker_id=clips[index][2],
            text=clips[index][3],
            start_s=timed.start_s,
            end_s=timed.end_s,
        )
        for index, timed in enumerate(timed_turns)
    ]

    destination_dir = Path(output_dir) if output_dir is not None else cache_root / content_hash
    destination_dir.mkdir(parents=True, exist_ok=True)
    wav_path = destination_dir / f"{content_hash}.wav"
    mp3_path = destination_dir / f"{content_hash}.mp3"
    wav_path.write_bytes(wav_bytes)
    _convert_to_mp3(wav_path, mp3_path)

    artifact = AudioArtifact(
        path=mp3_path,
        wav_path=wav_path,
        duration_s=measured_duration_s,
        sample_rate=sample_rate,
        speakers=speaker_ids,
        turns=timed_turns,
    )

    cached_wav.parent.mkdir(parents=True, exist_ok=True)
    if wav_path != cached_wav:
        cached_wav.write_bytes(wav_bytes)
    if mp3_path != cached_mp3:
        cached_mp3.write_bytes(mp3_path.read_bytes())
    manifest.write_text(
        json.dumps(
            {
                "duration_s": artifact.duration_s,
                "sample_rate": artifact.sample_rate,
                "speakers": artifact.speakers,
                "turns": [asdict(turn) for turn in artifact.turns],
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    _write_request_cache(
        request_path,
        request_hash,
        content_hash,
        {speaker_id: selection.voice_id for speaker_id, selection in voice_map.items()},
    )
    return artifact


def synthesize(
    script: Script,
    provider: TTSProvider,
    **kwargs: Any,
) -> AudioArtifact:
    """Compatibility shorthand for synthesize_script."""
    return synthesize_script(script, provider, **kwargs)
