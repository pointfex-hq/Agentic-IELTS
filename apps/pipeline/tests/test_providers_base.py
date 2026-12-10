"""Contract and adapter tests for the provider evaluation candidates."""

import base64
import importlib.util
import io
import json
import wave
from pathlib import Path
from types import ModuleType

import httpx
import pytest
from asr.base import (
    GoogleCloudSpeechToTextProvider,
    OpenAIWhisperProvider,
)
from tts.base import (
    ElevenLabsTTSProvider,
    GoogleCloudTTSProvider,
)

SCRIPT = Path("apps/pipeline/scripts/eval_tts_asr.py")


def _load_eval_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("eval_tts_asr", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _wav(seconds: float = 0.5, sample_rate: int = 8000) -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(b"\x00\x00" * int(seconds * sample_rate))
    return output.getvalue()


def _client(handler: httpx.MockTransport) -> httpx.Client:
    return httpx.Client(transport=handler)


def test_provider_factories_skip_when_credentials_are_missing() -> None:
    assert ElevenLabsTTSProvider.from_env({}) is None
    assert GoogleCloudTTSProvider.from_env({}) is None
    assert OpenAIWhisperProvider.from_env({}) is None
    assert GoogleCloudSpeechToTextProvider.from_env({}) is None
    assert GoogleCloudSpeechToTextProvider.from_env({"GOOGLE_CLOUD_ACCESS_TOKEN": "token"}) is None


def test_elevenlabs_adapter_lists_voices_and_synthesizes() -> None:
    audio = _wav()
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "voices": [
                        {
                            "voice_id": "voice-1",
                            "name": "English Voice",
                            "labels": {"language": "English", "accent": "British"},
                        }
                    ]
                },
                headers={"x-ratelimit-remaining": "9"},
            )
        return httpx.Response(200, content=audio, headers={"x-ratelimit-remaining": "9"})

    provider = ElevenLabsTTSProvider("secret", http_client=_client(httpx.MockTransport(handler)))
    voices = provider.list_voices()
    result = provider.synthesize("Hello there.", voices[0].id)

    assert voices[0].accent == "British"
    assert result == audio
    assert requests[0].url.path == "/v2/voices"
    assert requests[0].headers["xi-api-key"] == "secret"
    assert requests[1].url.path == "/v1/text-to-speech/voice-1"
    assert json.loads(requests[1].content)["text"] == "Hello there."
    assert provider.last_rate_limit_headers == {"x-ratelimit-remaining": "9"}


def test_google_tts_adapter_uses_documented_json_shapes() -> None:
    audio = _wav()
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "voices": [
                        {
                            "name": "en-GB-Neural2-A",
                            "languageCodes": ["en-GB"],
                            "ssmlGender": "FEMALE",
                        }
                    ]
                },
            )
        return httpx.Response(200, json={"audioContent": base64.b64encode(audio).decode()})

    provider = GoogleCloudTTSProvider(
        "access-token", http_client=_client(httpx.MockTransport(handler))
    )
    voices = provider.list_voices()
    result = provider.synthesize("<speak>Hello.</speak>", voices[0].id, ssml=True)

    assert voices[0].language_codes == ("en-GB",)
    assert result == audio
    assert requests[0].url.path.endswith("/voices")
    assert requests[1].url.path.endswith("/text:synthesize")
    assert requests[1].headers["authorization"] == "Bearer access-token"
    assert json.loads(requests[1].content)["input"] == {"ssml": "<speak>Hello.</speak>"}


def test_openai_whisper_adapter_returns_word_timestamps(tmp_path: Path) -> None:
    audio_path = tmp_path / "sample.wav"
    audio_path.write_bytes(b"audio")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "text": "Good morning.",
                "words": [
                    {"word": "Good", "start": 0.0, "end": 0.3},
                    {"word": "morning.", "start": 0.31, "end": 0.8},
                ],
            },
        )

    provider = OpenAIWhisperProvider("secret", http_client=_client(httpx.MockTransport(handler)))
    transcript = provider.transcribe(audio_path)

    assert transcript.source == "asr"
    assert transcript.segments[0].text == "Good morning."
    assert transcript.segments[0].words[1].end_s == 0.8
    assert seen[0].headers["authorization"] == "Bearer secret"
    assert b"whisper-1" in seen[0].content
    assert b"timestamp_granularities[]" in seen[0].content


def test_google_speech_adapter_returns_word_timestamps(tmp_path: Path) -> None:
    audio_path = tmp_path / "sample.wav"
    audio_path.write_bytes(b"audio")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "alternatives": [
                            {
                                "transcript": "Good morning.",
                                "words": [
                                    {
                                        "word": "Good",
                                        "startOffset": "0s",
                                        "endOffset": "0.3s",
                                    },
                                    {
                                        "word": "morning.",
                                        "startOffset": "0.31s",
                                        "endOffset": "0.8s",
                                    },
                                ],
                            }
                        ]
                    }
                ]
            },
        )

    provider = GoogleCloudSpeechToTextProvider(
        "access-token",
        "project-id",
        http_client=_client(httpx.MockTransport(handler)),
    )
    transcript = provider.transcribe(audio_path, language="en")

    assert transcript.segments[0].text == "Good morning."
    assert transcript.segments[0].words[0].start_s == 0
    assert "/projects/project-id/locations/global/recognizers/_:recognize" in str(seen[0].url)
    request_body = json.loads(seen[0].content)
    assert request_body["config"]["features"]["enableWordTimeOffsets"] is True
    assert request_body["config"]["languageCodes"] == ["en-US"]
    assert request_body["content"] == base64.b64encode(b"audio").decode()


def test_wer_normalizes_case_and_punctuation_and_counts_edits() -> None:
    wer = _load_eval_script().word_error_rate

    assert wer("The cat sat.", "the cat sat") == 0
    assert wer("the cat sat", "the cat sits") == pytest.approx(1 / 3)
    assert wer("one two", "one") == pytest.approx(1 / 2)
    assert wer("one", "one two") == pytest.approx(1)
    assert wer("", "") == 0
    assert wer("", "extra") == 1


def test_cost_estimators_use_audio_hour_units() -> None:
    module = _load_eval_script()

    assert module.estimate_tts_cost_per_audio_hour(1000, 60, 2.0) == 120.0
    assert module.estimate_tts_cost_per_audio_hour(1000, 60, None) is None
    assert module.estimate_asr_cost_per_audio_hour(0.01) == 0.6


def test_fixed_samples_and_price_placeholders_load() -> None:
    module = _load_eval_script()
    samples = module.load_samples()
    prices = module.load_price_table(module.PRICE_FILE)

    assert len(samples) == 5
    assert samples[0].turns[0].speaker == "Nadia"
    assert "Nadia:" not in samples[0].reference_text
    assert len(prices) == 4
    assert prices["elevenlabs"]["tts_usd_per_1000_characters"] is None


def test_turn_audio_is_combined_with_a_measured_pause() -> None:
    module = _load_eval_script()

    combined = module.combine_wav_turns([_wav(), _wav()], pause_ms=350)

    assert module.wav_duration_s(combined) == pytest.approx(1.35)
    with pytest.raises(ValueError, match="incompatible WAV formats"):
        module.combine_wav_turns([_wav(), _wav(sample_rate=16000)])


def test_report_preserves_human_listening_notes(tmp_path: Path) -> None:
    module = _load_eval_script()
    row = module.TTSResult(
        provider="ElevenLabs",
        sample="section1",
        status="Measured",
        voices="Voice A",
        accents="English",
        multispeaker="Documented",
        ssml_pause="Documented",
        characters=20,
        duration_s=3.0,
        latency_s=1.0,
        cost_per_hour=None,
        rate_limits="none",
        audio_file="sample.wav",
    )
    report_path = tmp_path / "report.md"
    report_path.write_text(
        "\n".join(
            (
                "## Benchmark",
                module.REPORT_START,
                "| Provider | Sample | Status | Voices | Accents | Multi | SSML | Characters "
                "| Audio | Latency | Cost | Rate limits | Audio file | Listening notes |",
                "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
                "| ElevenLabs | section1 | old | — | — | — | — | — | — | — | — | — | "
                "sample.wav | Clear second speaker, natural\\|measured pause |",
                module.REPORT_END,
                "",
                "## Decision",
                "",
                "## Assumptions",
                "",
            )
        ),
        encoding="utf-8",
    )

    module.update_report(report_path, [row], [])
    updated = report_path.read_text(encoding="utf-8")

    assert "Clear second speaker, natural\\|measured pause" in updated
    assert "section1" in updated
    assert "\n## Decision\n\n## Assumptions" in updated
