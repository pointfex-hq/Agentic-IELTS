"""Provider-neutral speech recognition contract and candidate adapters."""

from __future__ import annotations

import base64
import io
import mimetypes
import os
import wave
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote
from uuid import uuid4

import httpx

from listening_core.schemas.transcript import Segment, Transcript, Word

OPENAI_TRANSCRIPTIONS_URL = "https://api.openai.com/v1/audio/transcriptions"
GOOGLE_SPEECH_URL = "https://speech.googleapis.com/v2"
GOOGLE_MAX_CHUNK_DURATION_S = 54


class ASRProvider(Protocol):
    """Transcribe an audio path to the shared Transcript schema."""

    name: str

    def transcribe(self, audio_path: Path, language: str = "en") -> Transcript: ...


class ASRProviderError(RuntimeError):
    """An ASR provider request failed or returned an invalid response."""


def _request_json(
    client: httpx.Client,
    url: str,
    *,
    provider: str,
    timeout_s: float,
    **kwargs: Any,
) -> tuple[httpx.Response, object]:
    try:
        response = client.post(url, timeout=timeout_s, **kwargs)
    except httpx.TimeoutException as exc:
        raise ASRProviderError(f"{provider} request timed out") from exc
    except httpx.TransportError as exc:
        raise ASRProviderError(f"{provider} connection failed") from exc
    if response.status_code >= 400:
        raise ASRProviderError(f"{provider} returned HTTP {response.status_code}")
    try:
        return response, response.json()
    except ValueError as exc:
        raise ASRProviderError(f"{provider} returned invalid JSON") from exc


def _words(items: object, *, provider: str) -> list[Word]:
    if not isinstance(items, list):
        return []
    result: list[Word] = []
    for item in items:
        if not isinstance(item, dict):
            raise ASRProviderError(f"{provider} returned an invalid word entry")
        word = item.get("word")
        start = item.get("start")
        end = item.get("end")
        if not isinstance(word, str) or not isinstance(start, (int, float)):
            raise ASRProviderError(f"{provider} returned an invalid word timestamp")
        if not isinstance(end, (int, float)):
            raise ASRProviderError(f"{provider} returned an invalid word timestamp")
        result.append(Word(w=word, start_s=float(start), end_s=float(end)))
    return result


def _transcript(text: str, words: list[Word]) -> Transcript:
    segments: list[Segment] = []
    if text:
        start_s = min((word.start_s for word in words), default=0.0)
        end_s = max((word.end_s for word in words), default=0.0)
        segments.append(
            Segment(
                start_s=start_s,
                end_s=end_s,
                speaker="unknown",
                text=text,
                words=words,
            )
        )
    return Transcript(audio_id=uuid4(), source="asr", segments=segments)


class OpenAIWhisperProvider:
    """OpenAI's documented audio transcriptions endpoint, using Whisper-1."""

    name = "openai_whisper"

    def __init__(
        self,
        api_key: str,
        *,
        timeout_s: float = 120.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("OpenAI API key must not be empty")
        self._api_key = api_key
        self._timeout_s = timeout_s
        self._http = http_client or httpx.Client()
        self.last_rate_limit_headers: dict[str, str] = {}

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        http_client: httpx.Client | None = None,
    ) -> OpenAIWhisperProvider | None:
        source = os.environ if env is None else env
        api_key = source.get("OPENAI_API_KEY", "")
        return cls(api_key, http_client=http_client) if api_key else None

    def transcribe(self, audio_path: Path, language: str = "en") -> Transcript:
        audio = audio_path.read_bytes()
        mime_type = mimetypes.guess_type(audio_path.name)[0] or "application/octet-stream"
        response, payload = _request_json(
            self._http,
            OPENAI_TRANSCRIPTIONS_URL,
            provider="OpenAI Whisper",
            timeout_s=self._timeout_s,
            headers={"Authorization": f"Bearer {self._api_key}"},
            data={
                "model": "whisper-1",
                "language": language,
                "response_format": "verbose_json",
                "timestamp_granularities[]": "word",
            },
            files={"file": (audio_path.name, audio, mime_type)},
        )
        self.last_rate_limit_headers = _rate_limit_headers(response)
        if not isinstance(payload, dict) or not isinstance(payload.get("text"), str):
            raise ASRProviderError("OpenAI Whisper returned no transcript text")
        words = _words(payload.get("words"), provider="OpenAI Whisper")
        return _transcript(payload["text"], words)


class GoogleCloudSpeechToTextProvider:
    """Google Cloud Speech-to-Text V2 REST API using an env-provided OAuth token."""

    name = "google_cloud_speech_to_text"

    def __init__(
        self,
        access_token: str,
        project_id: str,
        *,
        location: str = "global",
        recognizer: str = "_",
        timeout_s: float = 120.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        if not access_token:
            raise ValueError("Google Cloud access token must not be empty")
        if not project_id or not location or not recognizer:
            raise ValueError("Google Cloud project, location, and recognizer must not be empty")
        self._access_token = access_token
        self._project_id = project_id
        self._location = location
        self._recognizer = recognizer
        self._timeout_s = timeout_s
        self._http = http_client or httpx.Client()
        self.last_rate_limit_headers: dict[str, str] = {}

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        http_client: httpx.Client | None = None,
    ) -> GoogleCloudSpeechToTextProvider | None:
        source = os.environ if env is None else env
        access_token = source.get("GOOGLE_CLOUD_ACCESS_TOKEN", "")
        project_id = source.get("GOOGLE_CLOUD_PROJECT", "")
        if not access_token or not project_id:
            return None
        return cls(
            access_token,
            project_id,
            location=source.get("GOOGLE_CLOUD_SPEECH_LOCATION", "global"),
            recognizer=source.get("GOOGLE_CLOUD_SPEECH_RECOGNIZER", "_"),
            http_client=http_client,
        )

    def transcribe(self, audio_path: Path, language: str = "en") -> Transcript:
        audio = audio_path.read_bytes()
        chunks = _split_wav_chunks(audio)
        recognizer_path = (
            f"projects/{quote(self._project_id, safe='')}/locations/"
            f"{quote(self._location, safe='')}/recognizers/{quote(self._recognizer, safe='')}"
        )
        url = f"{GOOGLE_SPEECH_URL}/{recognizer_path}:recognize"
        texts: list[str] = []
        words: list[Word] = []
        for chunk_audio, offset_s in chunks:
            response, payload = _request_json(
                self._http,
                url,
                provider="Google Cloud Speech-to-Text",
                timeout_s=self._timeout_s,
                headers={"Authorization": f"Bearer {self._access_token}"},
                json={
                    "config": {
                        "autoDecodingConfig": {},
                        "languageCodes": ["en-US" if language == "en" else language],
                        "model": "long",
                        "features": {"enableWordTimeOffsets": True},
                    },
                    "content": base64.b64encode(chunk_audio).decode("ascii"),
                },
            )
            self.last_rate_limit_headers = _rate_limit_headers(response)
            if not isinstance(payload, dict) or not isinstance(payload.get("results", []), list):
                raise ASRProviderError("Google Cloud Speech-to-Text returned invalid results")

            for result in payload.get("results", []):
                if not isinstance(result, dict):
                    raise ASRProviderError("Google Cloud Speech-to-Text returned an invalid result")
                alternatives = result.get("alternatives") or []
                if not isinstance(alternatives, list):
                    raise ASRProviderError(
                        "Google Cloud Speech-to-Text returned invalid alternatives"
                    )
                if alternatives and isinstance(alternatives[0], dict):
                    alternative: Mapping[str, Any] = alternatives[0]
                    text = alternative.get("transcript")
                    if isinstance(text, str):
                        texts.append(text)
                    word_items = alternative.get("words") or []
                    if not isinstance(word_items, list):
                        raise ASRProviderError("Google Cloud Speech-to-Text returned invalid words")
                    for item in word_items:
                        if not isinstance(item, dict):
                            raise ASRProviderError(
                                "Google Cloud Speech-to-Text returned an invalid word"
                            )
                        token = item.get("word")
                        start = _google_duration(item.get("startOffset"))
                        end = _google_duration(item.get("endOffset"))
                        if not isinstance(token, str) or start is None or end is None:
                            raise ASRProviderError(
                                "Google Cloud Speech-to-Text returned an invalid word timestamp"
                            )
                        words.append(Word(w=token, start_s=offset_s + start, end_s=offset_s + end))
        return _transcript(" ".join(texts), words)


def _split_wav_chunks(audio: bytes) -> list[tuple[bytes, float]]:
    try:
        with wave.open(io.BytesIO(audio), "rb") as wav_file:
            params = wav_file.getparams()
            sample_rate = wav_file.getframerate()
            if sample_rate <= 0:
                raise ValueError("WAV sample rate must be greater than zero")
            frames_per_chunk = sample_rate * GOOGLE_MAX_CHUNK_DURATION_S
            chunks: list[tuple[bytes, float]] = []
            frame_offset = 0
            while frames := wav_file.readframes(frames_per_chunk):
                chunk = io.BytesIO()
                with wave.open(chunk, "wb") as chunk_file:
                    chunk_file.setnchannels(params.nchannels)
                    chunk_file.setsampwidth(params.sampwidth)
                    chunk_file.setframerate(sample_rate)
                    chunk_file.writeframes(frames)
                chunks.append((chunk.getvalue(), frame_offset / sample_rate))
                frame_offset += len(frames) // (params.nchannels * params.sampwidth)
    except (wave.Error, EOFError) as exc:
        raise ValueError("Google Cloud Speech-to-Text requires a readable WAV file") from exc
    if not chunks:
        raise ValueError("Google Cloud Speech-to-Text requires a non-empty WAV file")
    return chunks


def _google_duration(value: object) -> float | None:
    if not isinstance(value, str) or not value.endswith("s"):
        return None
    try:
        return float(value[:-1])
    except ValueError:
        return None


def _rate_limit_headers(response: httpx.Response) -> dict[str, str]:
    return {
        name: value
        for name, value in response.headers.items()
        if "ratelimit" in name.lower() or "rate-limit" in name.lower()
    }
