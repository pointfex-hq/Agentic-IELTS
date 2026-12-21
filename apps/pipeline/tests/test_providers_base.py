"""Contract and adapter tests for the provider evaluation candidates."""

import base64
import importlib.util
import io
import json
import wave
from pathlib import Path
from types import ModuleType
from uuid import uuid4

import httpx
import pytest
from asr.base import (
    ASRProviderError,
    GoogleCloudSpeechToTextProvider,
    OpenAIWhisperProvider,
)
from tts.base import (
    ElevenLabsTTSProvider,
    GoogleCloudTTSProvider,
    TTSProviderError,
    VoiceInfo,
)

from listening_core.schemas.transcript import Transcript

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
                            "labels": {"accent": "British"},
                            "verified_languages": [{"language_id": "en-GB"}],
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
    assert voices[0].language_codes == ("en-GB",)
    assert result == audio
    assert requests[0].url.path == "/v2/voices"
    assert requests[0].headers["xi-api-key"] == "secret"
    assert requests[1].url.path == "/v1/text-to-speech/voice-1"
    assert json.loads(requests[1].content)["text"] == "Hello there."
    # 44.1 kHz WAV is refused below the ElevenLabs Pro plan.
    assert requests[1].url.params["output_format"] == "wav_24000"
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


def test_google_tts_adapter_accepts_an_api_key() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"voices": []})

    http = _client(httpx.MockTransport(handler))
    assert GoogleCloudTTSProvider(api_key="key-1", http_client=http).list_voices() == []
    assert requests[0].headers["x-goog-api-key"] == "key-1"
    assert "authorization" not in requests[0].headers
    assert "key-1" not in str(requests[0].url)
    with pytest.raises(ValueError, match="either an access token or an API key"):
        GoogleCloudTTSProvider()
    with pytest.raises(ValueError, match="either an access token or an API key"):
        GoogleCloudTTSProvider("token", api_key="key")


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
    audio = _wav()
    audio_path.write_bytes(audio)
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
    assert request_body["content"] == base64.b64encode(audio).decode()


def test_google_speech_chunks_wav_and_offsets_word_timestamps(tmp_path: Path) -> None:
    audio_path = tmp_path / "long-sample.wav"
    audio = _wav(seconds=110)
    audio_path.write_bytes(audio)
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        index = len(calls)
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "alternatives": [
                            {
                                "transcript": f"chunk {index}",
                                "words": [
                                    {
                                        "word": f"chunk{index}",
                                        "startOffset": "1s",
                                        "endOffset": "2s",
                                    }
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
    transcript = provider.transcribe(audio_path)

    assert len(calls) == 3
    chunk_durations = [
        _wav_duration(base64.b64decode(json.loads(call.content)["content"])) for call in calls
    ]
    assert chunk_durations == pytest.approx([54, 54, 2])
    assert all(duration < 55 for duration in chunk_durations)
    segment = transcript.segments[0]
    assert segment.text == "chunk 1 chunk 2 chunk 3"
    assert [word.start_s for word in segment.words] == [1, 55, 109]
    assert [word.end_s for word in segment.words] == [2, 56, 110]


def _wav_duration(audio: bytes) -> float:
    with wave.open(io.BytesIO(audio), "rb") as wav_file:
        return wav_file.getnframes() / wav_file.getframerate()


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


def test_price_table_error_explains_json_syntax_requirement(tmp_path: Path) -> None:
    module = _load_eval_script()
    price_file = tmp_path / "prices.yaml"
    price_file.write_text("providers:\n  elevenlabs: {}\n", encoding="utf-8")

    with pytest.raises(ValueError, match="JSON syntax \\(valid YAML-compatible JSON\\)"):
        module.load_price_table(price_file)


def test_english_voice_defaults_prefer_en_gb_and_accept_unlabelled() -> None:
    module = _load_eval_script()
    voices = [
        VoiceInfo(id="en-au", name="Australian", language_codes=("en-AU",)),
        VoiceInfo(id="en-gb", name="British", language_codes=("en-GB",)),
        VoiceInfo(id="unknown", name="Unlabelled", language_codes=()),
    ]

    assert [voice.id for voice in module._english_voices(voices)] == ["en-gb", "en-au"]
    assert module._english_voices([voices[-1]]) == [voices[-1]]


def test_voice_selection_argument_parses_provider_and_ids() -> None:
    module = _load_eval_script()
    parse_voice_selection = module.parse_voice_selection

    assert parse_voice_selection("elevenlabs=voice-a,voice-b") == (
        "elevenlabs",
        ["voice-a", "voice-b"],
    )
    with pytest.raises(module.argparse.ArgumentTypeError, match="--voices must be provider=id,id"):
        parse_voice_selection("unknown=voice-a")


def test_benchmarks_record_provider_and_sample_failures_and_continue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _load_eval_script()
    good_sample = module.Sample("good", (module.TextTurn("Nadia", "hello"),))
    failed_sample = module.Sample("failed", (module.TextTurn("Nadia", "fail"),))
    bad_wav_sample = module.Sample("bad-wav", (module.TextTurn("Nadia", "bad wav"),))
    samples = [good_sample, failed_sample, bad_wav_sample]
    english_voices = [
        VoiceInfo(id="en-AU", name="Australian", language_codes=("en-AU",)),
        VoiceInfo(id="en-GB", name="British", language_codes=("en-GB",)),
    ]

    class FakeTTS:
        name = "fake_tts"

        def __init__(self, fail_on_sample: bool = True) -> None:
            self.used_voices: list[str] = []
            self.fail_on_sample = fail_on_sample

        def list_voices(self) -> list[VoiceInfo]:
            return english_voices

        def synthesize(self, text: str, voice: str, **opts: object) -> bytes:
            self.used_voices.append(voice)
            if self.fail_on_sample and text == "fail":
                raise TTSProviderError("HTTP 429")
            return b"not a wav" if self.fail_on_sample and text == "bad wav" else _wav()

    class FakeASR:
        name = "fake_asr"

        def transcribe(self, audio_path: Path, language: str = "en") -> Transcript:
            if audio_path.name == "bad.wav":
                raise ASRProviderError("request timed out")
            return Transcript(audio_id=uuid4(), source="asr", segments=[])

    failing_tts = FakeTTS()
    working_tts = FakeTTS(fail_on_sample=False)
    monkeypatch.setattr(module.ElevenLabsTTSProvider, "from_env", lambda: failing_tts)
    monkeypatch.setattr(module.GoogleCloudTTSProvider, "from_env", lambda: working_tts)

    tts_results, audio_samples = module.benchmark_tts(
        samples,
        {},
        tmp_path,
        voice_selections={"elevenlabs": ["en-AU"]},
    )

    eleven_results = [row for row in tts_results if row.provider == "ElevenLabs"]
    google_results = [row for row in tts_results if row.provider == "Google Cloud Text-to-Speech"]
    assert [row.status for row in eleven_results] == [
        "Measured",
        "Error: HTTP 429",
        "Error: TTS response is not a readable WAV file",
    ]
    assert all(row.status == "Measured" for row in google_results)
    assert failing_tts.used_voices == ["en-AU", "en-AU", "en-AU"]
    assert working_tts.used_voices == ["en-GB", "en-GB", "en-GB"]
    assert len(audio_samples) == 4

    monkeypatch.setattr(module.OpenAIWhisperProvider, "from_env", lambda: FakeASR())
    monkeypatch.setattr(module.GoogleCloudSpeechToTextProvider, "from_env", lambda: FakeASR())
    asr_samples = [
        module.AudioSample("tts", good_sample, tmp_path / "good.wav", 1.0),
        module.AudioSample("tts", failed_sample, tmp_path / "bad.wav", 1.0),
    ]
    asr_results = module.benchmark_asr(asr_samples, {})

    assert len(asr_results) == 4
    assert [row.status for row in asr_results] == [
        "Measured",
        "Error: request timed out",
        "Measured",
        "Error: request timed out",
    ]
    report_path = tmp_path / "report.md"
    report_path.write_text(module.REPORT_FILE.read_text(encoding="utf-8"), encoding="utf-8")
    module.update_report(report_path, tts_results, asr_results)
    report = report_path.read_text(encoding="utf-8")
    assert "Error: HTTP 429" in report
    assert "Error: request timed out" in report
    assert "Measured" in report


def test_tts_audio_write_error_is_reported_and_other_samples_continue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _load_eval_script()
    samples = [
        module.Sample("write-fails", (module.TextTurn("Nadia", "first"),)),
        module.Sample("continues", (module.TextTurn("Nadia", "second"),)),
    ]

    class FakeTTS:
        def list_voices(self) -> list[VoiceInfo]:
            return [VoiceInfo(id="en-GB", name="British", language_codes=("en-GB",))]

        def synthesize(self, text: str, voice: str, **opts: object) -> bytes:
            return _wav()

    monkeypatch.setattr(module.ElevenLabsTTSProvider, "from_env", lambda: FakeTTS())
    monkeypatch.setattr(module.GoogleCloudTTSProvider, "from_env", lambda: FakeTTS())
    original_write_bytes = Path.write_bytes

    def write_bytes(path: Path, data: bytes) -> int:
        if path.name == "elevenlabs__write-fails.wav":
            raise OSError("disk full")
        return original_write_bytes(path, data)

    monkeypatch.setattr(Path, "write_bytes", write_bytes)

    results, audio_samples = module.benchmark_tts(samples, {}, tmp_path)

    assert [row.status for row in results[:2]] == ["Error: disk full", "Measured"]
    assert [row.status for row in results[2:]] == ["Measured", "Measured"]
    assert len(audio_samples) == 3

    report_path = tmp_path / "report.md"
    report_path.write_text(module.REPORT_FILE.read_text(encoding="utf-8"), encoding="utf-8")
    module.update_report(report_path, results, [])
    report = report_path.read_text(encoding="utf-8")
    assert "Error: disk full" in report
    assert "elevenlabs__continues.wav" in report
    assert "Google Cloud Text-to-Speech | write-fails | Measured" in report


def test_asr_audio_read_error_is_reported_and_other_samples_continue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _load_eval_script()
    samples = [
        module.Sample("before", (module.TextTurn("Nadia", "first"),)),
        module.Sample("missing", (module.TextTurn("Nadia", "missing"),)),
        module.Sample("after", (module.TextTurn("Nadia", "last"),)),
    ]
    readable_path = tmp_path / "readable.wav"
    readable_path.write_bytes(b"audio")
    asr_samples = []
    for sample in samples:
        audio_path = readable_path if sample.name != "missing" else tmp_path / "missing.wav"
        asr_samples.append(module.AudioSample("tts", sample, audio_path, 1.0))

    class FakeASR:
        def transcribe(self, audio_path: Path, language: str = "en") -> Transcript:
            audio_path.read_bytes()
            return Transcript(audio_id=uuid4(), source="asr", segments=[])

    monkeypatch.setattr(module.OpenAIWhisperProvider, "from_env", lambda: FakeASR())
    monkeypatch.setattr(module.GoogleCloudSpeechToTextProvider, "from_env", lambda: FakeASR())

    results = module.benchmark_asr(asr_samples, {})

    for provider_results in (results[:3], results[3:]):
        assert provider_results[0].status == "Measured"
        assert provider_results[1].status.startswith("Error:")
        assert "missing.wav" in provider_results[1].status
        assert provider_results[2].status == "Measured"

    report_path = tmp_path / "report.md"
    report_path.write_text(module.REPORT_FILE.read_text(encoding="utf-8"), encoding="utf-8")
    module.update_report(report_path, [], results)
    report = report_path.read_text(encoding="utf-8")
    assert "missing.wav" in report
    assert "Measured" in report


def test_tts_voice_listing_failure_is_recorded_for_provider_and_other_provider_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _load_eval_script()
    samples = [
        module.Sample("one", (module.TextTurn("Nadia", "hello"),)),
        module.Sample("two", (module.TextTurn("Nadia", "there"),)),
    ]

    class FailedListingProvider:
        def list_voices(self) -> list[VoiceInfo]:
            raise TTSProviderError("voice listing unavailable")

    class WorkingProvider:
        def list_voices(self) -> list[VoiceInfo]:
            return [VoiceInfo(id="en-GB", name="British", language_codes=("en-GB",))]

        def synthesize(self, text: str, voice: str, **opts: object) -> bytes:
            return _wav()

    monkeypatch.setattr(module.ElevenLabsTTSProvider, "from_env", lambda: FailedListingProvider())
    monkeypatch.setattr(module.GoogleCloudTTSProvider, "from_env", lambda: WorkingProvider())

    results, audio_samples = module.benchmark_tts(samples, {}, tmp_path)

    assert [row.status for row in results[:2]] == [
        "Error: voice listing unavailable",
        "Error: voice listing unavailable",
    ]
    assert [row.status for row in results[2:]] == ["Measured", "Measured"]
    assert len(audio_samples) == 2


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
