"""Provider-neutral text-to-speech contract and candidate adapters."""

from __future__ import annotations

import base64
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import quote

import httpx

ELEVENLABS_TTS_URL = "https://api.elevenlabs.io/v1/text-to-speech"
ELEVENLABS_VOICES_URL = "https://api.elevenlabs.io/v2/voices"
# 44.1 kHz WAV needs an ElevenLabs Pro plan; 24 kHz is enough for speech on any plan.
ELEVENLABS_OUTPUT_FORMAT = "wav_24000"
GOOGLE_TTS_URL = "https://texttospeech.googleapis.com/v1"
# An OAuth access token lasts about an hour; an API key does not expire.
GOOGLE_OAUTH_TOKEN_PREFIX = "ya29."


@dataclass(frozen=True)
class VoiceInfo:
    id: str
    name: str
    language_codes: tuple[str, ...]
    gender: str | None = None
    accent: str | None = None


class TTSProvider(Protocol):
    """Synthesize audio and enumerate voices without exposing vendor SDK types."""

    name: str

    def synthesize(self, text: str, voice: str, **opts: object) -> bytes: ...

    def list_voices(self) -> list[VoiceInfo]: ...


class TTSProviderError(RuntimeError):
    """A TTS provider request failed or returned an invalid response."""


def _request_json(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    provider: str,
    timeout_s: float,
    **kwargs: Any,
) -> tuple[httpx.Response, object]:
    try:
        response = client.request(method, url, timeout=timeout_s, **kwargs)
    except httpx.TimeoutException as exc:
        raise TTSProviderError(f"{provider} request timed out") from exc
    except httpx.TransportError as exc:
        raise TTSProviderError(f"{provider} connection failed") from exc

    if response.status_code >= 400:
        raise TTSProviderError(f"{provider} returned HTTP {response.status_code}")
    try:
        return response, response.json()
    except ValueError as exc:
        raise TTSProviderError(f"{provider} returned invalid JSON") from exc


def _rate_limit_headers(response: httpx.Response) -> dict[str, str]:
    return {
        name: value
        for name, value in response.headers.items()
        if "ratelimit" in name.lower() or "rate-limit" in name.lower()
    }


class ElevenLabsTTSProvider:
    """ElevenLabs text-to-speech API using its documented REST endpoints."""

    name = "elevenlabs"

    def __init__(
        self,
        api_key: str,
        *,
        timeout_s: float = 60.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("ElevenLabs API key must not be empty")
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
    ) -> ElevenLabsTTSProvider | None:
        source = os.environ if env is None else env
        api_key = source.get("ELEVENLABS_API_KEY", "")
        return cls(api_key, http_client=http_client) if api_key else None

    def synthesize(self, text: str, voice: str, **opts: object) -> bytes:
        allowed = {"model_id", "output_format", "ssml", "language_code"}
        unsupported = set(opts) - allowed
        if unsupported:
            raise ValueError(f"Unsupported ElevenLabs options: {', '.join(sorted(unsupported))}")

        model_id = opts.get("model_id", "eleven_multilingual_v2")
        output_format = opts.get("output_format", ELEVENLABS_OUTPUT_FORMAT)
        if not isinstance(model_id, str) or not isinstance(output_format, str):
            raise ValueError("model_id and output_format must be strings")
        ssml = opts.get("ssml", False)
        if not isinstance(ssml, bool):
            raise ValueError("ssml must be a boolean")
        body: dict[str, object] = {"text": text, "model_id": model_id}
        language_code = opts.get("language_code")
        if language_code is not None:
            if not isinstance(language_code, str):
                raise ValueError("language_code must be a string")
            body["language_code"] = language_code

        try:
            response = self._http.post(
                f"{ELEVENLABS_TTS_URL}/{quote(voice, safe='')}",
                params={"output_format": output_format},
                json=body,
                headers={"xi-api-key": self._api_key, "Accept": "audio/wav"},
                timeout=self._timeout_s,
            )
        except httpx.TimeoutException as exc:
            raise TTSProviderError("ElevenLabs request timed out") from exc
        except httpx.TransportError as exc:
            raise TTSProviderError("ElevenLabs connection failed") from exc
        self.last_rate_limit_headers = _rate_limit_headers(response)
        if response.status_code >= 400:
            raise TTSProviderError(f"ElevenLabs returned HTTP {response.status_code}")
        return response.content

    def list_voices(self) -> list[VoiceInfo]:
        voices: list[VoiceInfo] = []
        next_page_token: str | None = None
        while True:
            params: dict[str, object] = {"page_size": 100}
            if next_page_token:
                params["next_page_token"] = next_page_token
            response, payload = _request_json(
                self._http,
                "GET",
                ELEVENLABS_VOICES_URL,
                provider="ElevenLabs",
                timeout_s=self._timeout_s,
                params=params,
                headers={"xi-api-key": self._api_key},
            )
            self.last_rate_limit_headers = _rate_limit_headers(response)
            if not isinstance(payload, dict) or not isinstance(payload.get("voices"), list):
                raise TTSProviderError("ElevenLabs returned an unexpected voices response")

            for item in payload["voices"]:
                if not isinstance(item, dict):
                    raise TTSProviderError("ElevenLabs returned an invalid voice entry")
                voice_id = item.get("voice_id")
                name = item.get("name")
                labels = item.get("labels") or {}
                if not isinstance(voice_id, str) or not isinstance(name, str):
                    raise TTSProviderError("ElevenLabs voice is missing its ID or name")
                if not isinstance(labels, dict):
                    labels = {}
                language = labels.get("language")
                language_codes: list[str] = []
                if isinstance(language, str):
                    language_codes.append(language)
                else:
                    verified_languages = item.get("verified_languages")
                    if isinstance(verified_languages, list):
                        for verified_language in verified_languages:
                            if isinstance(verified_language, str):
                                language_codes.append(verified_language)
                            elif isinstance(verified_language, dict):
                                for key in ("language_id", "language"):
                                    code = verified_language.get(key)
                                    if isinstance(code, str):
                                        language_codes.append(code)
                voices.append(
                    VoiceInfo(
                        id=voice_id,
                        name=name,
                        language_codes=tuple(dict.fromkeys(language_codes)),
                        gender=labels.get("gender")
                        if isinstance(labels.get("gender"), str)
                        else None,
                        accent=labels.get("accent")
                        if isinstance(labels.get("accent"), str)
                        else None,
                    )
                )

            page_token = payload.get("next_page_token")
            next_page_token = page_token if isinstance(page_token, str) and page_token else None
            if next_page_token is None:
                return voices


class GoogleCloudTTSProvider:
    """Google Cloud Text-to-Speech REST API, signed in with an API key or an OAuth token."""

    name = "google_cloud_text_to_speech"

    def __init__(
        self,
        access_token: str = "",
        *,
        api_key: str = "",
        timeout_s: float = 60.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        if bool(access_token) == bool(api_key):
            raise ValueError("Google Cloud needs either an access token or an API key")
        self._auth_headers = (
            {"X-Goog-Api-Key": api_key} if api_key else {"Authorization": f"Bearer {access_token}"}
        )
        self._timeout_s = timeout_s
        self._http = http_client or httpx.Client()
        self.last_rate_limit_headers: dict[str, str] = {}

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        http_client: httpx.Client | None = None,
    ) -> GoogleCloudTTSProvider | None:
        source = os.environ if env is None else env
        access_token = source.get("GOOGLE_CLOUD_ACCESS_TOKEN", "")
        return cls(access_token, http_client=http_client) if access_token else None

    def synthesize(self, text: str, voice: str, **opts: object) -> bytes:
        allowed = {"ssml", "language_code", "speaking_rate", "pitch"}
        unsupported = set(opts) - allowed
        if unsupported:
            raise ValueError(
                f"Unsupported Google Cloud TTS options: {', '.join(sorted(unsupported))}"
            )
        ssml = opts.get("ssml", False)
        if not isinstance(ssml, bool):
            raise ValueError("ssml must be a boolean")

        language_code = opts.get("language_code")
        if language_code is None:
            language_code = "-".join(voice.split("-")[:2])
        if not isinstance(language_code, str):
            raise ValueError("language_code must be a string")
        audio_config: dict[str, object] = {
            "audioEncoding": "LINEAR16",
            "sampleRateHertz": 22050,
        }
        for option, field in (("speaking_rate", "speakingRate"), ("pitch", "pitch")):
            value = opts.get(option)
            if value is not None:
                if not isinstance(value, (int, float)):
                    raise ValueError(f"{option} must be a number")
                audio_config[field] = value
        body = {
            "input": {"ssml" if ssml else "text": text},
            "voice": {"languageCode": language_code, "name": voice},
            "audioConfig": audio_config,
        }
        response, payload = _request_json(
            self._http,
            "POST",
            f"{GOOGLE_TTS_URL}/text:synthesize",
            provider="Google Cloud Text-to-Speech",
            timeout_s=self._timeout_s,
            json=body,
            headers=self._auth_headers,
        )
        self.last_rate_limit_headers = _rate_limit_headers(response)
        if not isinstance(payload, dict) or not isinstance(payload.get("audioContent"), str):
            raise TTSProviderError("Google Cloud TTS returned no audioContent")
        try:
            return base64.b64decode(payload["audioContent"], validate=True)
        except ValueError as exc:
            raise TTSProviderError("Google Cloud TTS returned invalid audioContent") from exc

    def list_voices(self) -> list[VoiceInfo]:
        response, payload = _request_json(
            self._http,
            "GET",
            f"{GOOGLE_TTS_URL}/voices",
            provider="Google Cloud Text-to-Speech",
            timeout_s=self._timeout_s,
            headers=self._auth_headers,
        )
        self.last_rate_limit_headers = _rate_limit_headers(response)
        if not isinstance(payload, dict) or not isinstance(payload.get("voices"), list):
            raise TTSProviderError("Google Cloud TTS returned an unexpected voices response")
        voices: list[VoiceInfo] = []
        for item in payload["voices"]:
            if not isinstance(item, dict):
                raise TTSProviderError("Google Cloud TTS returned an invalid voice entry")
            voice_id = item.get("name")
            codes = item.get("languageCodes") or []
            if not isinstance(voice_id, str) or not isinstance(codes, list):
                raise TTSProviderError(
                    "Google Cloud TTS voice is missing its name or language codes"
                )
            language_codes = tuple(code for code in codes if isinstance(code, str))
            gender = item.get("ssmlGender")
            voices.append(
                VoiceInfo(
                    id=voice_id,
                    name=voice_id,
                    language_codes=language_codes,
                    gender=gender if isinstance(gender, str) else None,
                )
            )
        return voices
