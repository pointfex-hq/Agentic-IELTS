"""Benchmark the configured TTS and ASR candidates against fixed English samples.

Run from the repository root with:
    uv run --directory apps/pipeline python -m scripts.eval_tts_asr

The script writes measurements into the marked benchmark section of the decision note.
Audio samples are retained under the system temporary directory for human listening.
"""

import argparse
import io
import json
import re
import tempfile
import time
import wave
from dataclasses import dataclass
from pathlib import Path

from asr.base import (
    ASRProvider,
    ASRProviderError,
    GoogleCloudSpeechToTextProvider,
    OpenAIWhisperProvider,
)
from tts.base import (
    ElevenLabsTTSProvider,
    GoogleCloudTTSProvider,
    TTSProvider,
    TTSProviderError,
    VoiceInfo,
)

ROOT = Path(__file__).resolve().parents[3]
SAMPLE_DIR = ROOT / "apps" / "pipeline" / "seed" / "bench_scripts"
PRICE_FILE = ROOT / "apps" / "pipeline" / "seed" / "tts_asr_prices.yaml"
REPORT_FILE = ROOT / "docs" / "decisions" / "0001-tts-asr.md"
SAMPLE_NAMES = (
    "section1-booking-dialogue",
    "section2-community-announcement",
    "section3-student-discussion",
    "section4-academic-lecture",
    "accent-and-numbers-dialogue",
)
REPORT_START = "<!-- benchmark-results:start -->"
REPORT_END = "<!-- benchmark-results:end -->"
VOICE_LABEL = re.compile(r"^\[([^\]]+)\]\s*:\s*(.+)$")


@dataclass(frozen=True)
class TextTurn:
    speaker: str
    text: str


@dataclass(frozen=True)
class Sample:
    name: str
    turns: tuple[TextTurn, ...]

    @property
    def reference_text(self) -> str:
        return " ".join(turn.text for turn in self.turns)


@dataclass(frozen=True)
class AudioSample:
    source_provider: str
    sample: Sample
    path: Path
    duration_s: float


@dataclass(frozen=True)
class TTSResult:
    provider: str
    sample: str
    status: str
    voices: str
    accents: str
    multispeaker: str
    ssml_pause: str
    characters: int | None
    duration_s: float | None
    latency_s: float | None
    cost_per_hour: float | None
    rate_limits: str
    audio_file: str


@dataclass(frozen=True)
class ASRResult:
    provider: str
    source_provider: str
    sample: str
    status: str
    wer: float | None
    word_timestamps: str
    latency_s: float | None
    cost_per_hour: float | None
    rate_limits: str


TTS_CANDIDATES = (
    (
        "ElevenLabs",
        "elevenlabs",
        "ELEVENLABS_API_KEY",
        "Native multi-speaker conversation is available on select models; this benchmark "
        "makes separate single-voice calls per turn.",
        "Break/pause handling depends on the selected model; benchmark requests use plain text.",
        "https://elevenlabs.io/docs/overview/models",
    ),
    (
        "Google Cloud Text-to-Speech",
        "google_cloud_text_to_speech",
        "GOOGLE_CLOUD_ACCESS_TOKEN",
        "Experimental Studio two-speaker grouping is documented; this adapter uses "
        "text:synthesize one voice at a time.",
        "SSML is supported; benchmark requests use plain text.",
        "https://cloud.google.com/text-to-speech/docs/list-voices-and-types",
    ),
)


def word_error_rate(reference: str, hypothesis: str) -> float:
    """Return word-level Levenshtein distance divided by reference word count."""
    reference_words = _normalized_words(reference)
    hypothesis_words = _normalized_words(hypothesis)
    if not reference_words:
        return 0.0 if not hypothesis_words else 1.0

    previous = list(range(len(hypothesis_words) + 1))
    for row_index, reference_word in enumerate(reference_words, start=1):
        current = [row_index]
        for column_index, hypothesis_word in enumerate(hypothesis_words, start=1):
            substitution_cost = 0 if reference_word == hypothesis_word else 1
            current.append(
                min(
                    current[column_index - 1] + 1,
                    previous[column_index] + 1,
                    previous[column_index - 1] + substitution_cost,
                )
            )
        previous = current
    return previous[-1] / len(reference_words)


def _normalized_words(text: str) -> list[str]:
    return re.findall(r"\w+(?:['\u2019]\w+)*", text.casefold())


def estimate_tts_cost_per_audio_hour(
    characters: int, duration_s: float, usd_per_1000_characters: float | None
) -> float | None:
    if characters < 0:
        raise ValueError("characters must not be negative")
    if duration_s <= 0:
        raise ValueError("duration_s must be greater than zero")
    if usd_per_1000_characters is None:
        return None
    return characters * usd_per_1000_characters / 1000 / duration_s * 3600


def estimate_asr_cost_per_audio_hour(usd_per_audio_minute: float | None) -> float | None:
    return None if usd_per_audio_minute is None else usd_per_audio_minute * 60


def load_price_table(path: Path) -> dict[str, dict[str, float | None]]:
    """Load JSON-compatible YAML, avoiding an undeclared YAML runtime dependency."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(
            f"Cannot read price table {path}; file must use JSON syntax "
            f"(valid YAML-compatible JSON): {exc}"
        ) from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("providers"), dict):
        raise ValueError("Price table must contain a providers mapping")
    result: dict[str, dict[str, float | None]] = {}
    for name, entries in payload["providers"].items():
        if not isinstance(name, str) or not isinstance(entries, dict):
            raise ValueError("Price table provider entries must be mappings")
        result[name] = {}
        for key, value in entries.items():
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0
            ):
                raise ValueError(f"Price {name}.{key} must be a non-negative number or null")
            result[name][str(key)] = float(value) if value is not None else None
    return result


def load_samples(directory: Path = SAMPLE_DIR) -> list[Sample]:
    samples: list[Sample] = []
    for name in SAMPLE_NAMES:
        path = directory / f"{name}.txt"
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise ValueError(f"Cannot read benchmark sample {path}: {exc}") from exc
        samples.append(Sample(name=name, turns=parse_turns(text)))
    return samples


def parse_turns(text: str) -> tuple[TextTurn, ...]:
    parsed: list[tuple[str, str]] = []
    for line in text.splitlines():
        content = line.strip()
        if not content:
            continue
        match = VOICE_LABEL.match(content)
        if match:
            parsed.append((match.group(1).strip(), match.group(2).strip()))
        elif parsed:
            speaker, previous = parsed[-1]
            parsed[-1] = (speaker, f"{previous} {content}")
        else:
            parsed.append(("Speaker 1", content))
    if not parsed:
        raise ValueError("Benchmark samples must contain at least one non-empty line")
    return tuple(TextTurn(speaker=speaker, text=value) for speaker, value in parsed)


def wav_duration_s(audio: bytes) -> float:
    try:
        with wave.open(io.BytesIO(audio), "rb") as wav_file:
            rate = wav_file.getframerate()
            if rate <= 0:
                raise ValueError("WAV sample rate must be greater than zero")
            return wav_file.getnframes() / rate
    except (wave.Error, EOFError) as exc:
        raise ValueError("TTS response is not a readable WAV file") from exc


def combine_wav_turns(audio_turns: list[bytes], pause_ms: int = 350) -> bytes:
    if not audio_turns:
        raise ValueError("At least one audio turn is required")
    if pause_ms < 0:
        raise ValueError("pause_ms must not be negative")
    clips: list[tuple[tuple[int, int, int, int, str, str], bytes]] = []
    for audio in audio_turns:
        try:
            with wave.open(io.BytesIO(audio), "rb") as wav_file:
                params = wav_file.getparams()
                frames = wav_file.readframes(wav_file.getnframes())
        except (wave.Error, EOFError) as exc:
            raise ValueError("TTS response is not a readable WAV file") from exc
        clips.append(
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
    first = clips[0][0]
    if any(
        (clip[0][0], clip[0][1], clip[0][2], clip[0][4], clip[0][5])
        != (first[0], first[1], first[2], first[4], first[5])
        for clip in clips[1:]
    ):
        raise ValueError("TTS turns use incompatible WAV formats")

    channels, sample_width, sample_rate = first[:3]
    silence_value = b"\x80" if sample_width == 1 else b"\x00"
    silence = silence_value * (sample_width * int(sample_rate * pause_ms / 1000) * channels)
    output = io.BytesIO()
    with wave.open(output, "wb") as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(sample_width)
        wav_file.setframerate(sample_rate)
        for index, (_, frames) in enumerate(clips):
            if index:
                wav_file.writeframes(silence)
            wav_file.writeframes(frames)
    return output.getvalue()


def _english_voices(voices: list[VoiceInfo]) -> list[VoiceInfo]:
    english = [
        voice
        for voice in voices
        if any(
            code.casefold() == "english"
            or code.casefold() == "en"
            or code.casefold().startswith("en-")
            for code in voice.language_codes
        )
    ]
    if not english:
        english = [voice for voice in voices if not voice.language_codes]
    return sorted(
        english,
        key=lambda voice: (
            not any(
                code.casefold() == "en-gb" or code.casefold().startswith("en-gb-")
                for code in voice.language_codes
            ),
            voice.id,
            voice.name,
        ),
    )


def _voice_inventory(voices: list[VoiceInfo], selected: list[VoiceInfo]) -> tuple[str, str]:
    accents = sorted(
        {
            item
            for voice in voices
            for item in (*voice.language_codes, *((voice.accent,) if voice.accent else ()))
        }
    )
    shown_accents = accents[:20]
    if len(accents) > len(shown_accents):
        shown_accents.append(f"+{len(accents) - len(shown_accents)} more")
    selected_names = ", ".join(voice.name for voice in selected)
    voice_summary = f"{len(voices)} English voices available; generated with {selected_names}"
    accent_summary = ", ".join(shown_accents) if shown_accents else "Not supplied by API"
    return voice_summary, accent_summary


def _rate_limit_summary(provider: object) -> str:
    headers: object = getattr(provider, "last_rate_limit_headers", {})
    if not isinstance(headers, dict) or not headers:
        return "No rate-limit headers returned; verify project/account quota"
    return ", ".join(f"{key}: {value}" for key, value in sorted(headers.items()))


def _tts_capabilities(provider_id: str) -> tuple[str, str]:
    for _, candidate_id, _, multispeaker, ssml_pause, _ in TTS_CANDIDATES:
        if candidate_id == provider_id:
            return multispeaker, ssml_pause
    return "Not documented", "Not documented"


def benchmark_tts(
    samples: list[Sample],
    prices: dict[str, dict[str, float | None]],
    output_dir: Path,
    voice_selections: dict[str, list[str]] | None = None,
) -> tuple[list[TTSResult], list[AudioSample]]:
    providers: list[tuple[str, str, str, TTSProvider | None]] = [
        (
            "ElevenLabs",
            "elevenlabs",
            "ELEVENLABS_API_KEY",
            ElevenLabsTTSProvider.from_env(),
        ),
        (
            "Google Cloud Text-to-Speech",
            "google_cloud_text_to_speech",
            "GOOGLE_CLOUD_ACCESS_TOKEN",
            GoogleCloudTTSProvider.from_env(),
        ),
    ]
    output_dir.mkdir(parents=True, exist_ok=True)
    results: list[TTSResult] = []
    generated: list[AudioSample] = []

    for label, provider_id, env_name, provider in providers:
        multispeaker, ssml_pause = _tts_capabilities(provider_id)
        if provider is None:
            for sample in samples:
                results.append(
                    TTSResult(
                        provider=label,
                        sample=sample.name,
                        status=f"Skipped: {env_name} is not set",
                        voices="—",
                        accents="—",
                        multispeaker=multispeaker,
                        ssml_pause=ssml_pause,
                        characters=None,
                        duration_s=None,
                        latency_s=None,
                        cost_per_hour=None,
                        rate_limits="Not queried",
                        audio_file="—",
                    )
                )
            continue

        try:
            available_voices = provider.list_voices()
            english_voices = _english_voices(available_voices)
            configured_voice_ids = (voice_selections or {}).get(provider_id)
            if configured_voice_ids is None:
                if not english_voices:
                    raise ValueError(f"{label} returned no English voices")
                selectable_voices = english_voices
            else:
                if not configured_voice_ids:
                    raise ValueError(f"{label} voice selection must include at least one ID")
                candidate_voices = english_voices or available_voices
                voices_by_id = {voice.id: voice for voice in candidate_voices}
                missing_voice_ids = [
                    voice_id for voice_id in configured_voice_ids if voice_id not in voices_by_id
                ]
                if missing_voice_ids:
                    raise ValueError(
                        f"{label} does not provide voice IDs: {', '.join(missing_voice_ids)}"
                    )
                selectable_voices = [voices_by_id[voice_id] for voice_id in configured_voice_ids]
        except (OSError, TTSProviderError, ValueError) as exc:
            results.extend(
                TTSResult(
                    provider=label,
                    sample=sample.name,
                    status=f"Error: {exc}",
                    voices="—",
                    accents="—",
                    multispeaker=multispeaker,
                    ssml_pause=ssml_pause,
                    characters=None,
                    duration_s=None,
                    latency_s=None,
                    cost_per_hour=None,
                    rate_limits=_rate_limit_summary(provider),
                    audio_file="—",
                )
                for sample in samples
            )
            continue
        for sample in samples:
            speakers = list(dict.fromkeys(turn.speaker for turn in sample.turns))
            selected = {
                speaker: selectable_voices[index % len(selectable_voices)]
                for index, speaker in enumerate(speakers)
            }
            try:
                audio_turns: list[bytes] = []
                started = time.perf_counter()
                for turn in sample.turns:
                    audio_turns.append(provider.synthesize(turn.text, selected[turn.speaker].id))
                latency_s = time.perf_counter() - started
                audio = combine_wav_turns(audio_turns)
                duration_s = wav_duration_s(audio)
                filename = f"{provider_id}__{sample.name}.wav"
                audio_path = output_dir / filename
                audio_path.write_bytes(audio)
                selected_voices = list(dict.fromkeys(selected.values()))
                voice_summary, accent_summary = _voice_inventory(
                    english_voices or available_voices, selected_voices
                )
                characters = sum(len(turn.text) for turn in sample.turns)
                unit_price = prices.get(provider_id, {}).get("tts_usd_per_1000_characters")
                results.append(
                    TTSResult(
                        provider=label,
                        sample=sample.name,
                        status="Measured",
                        voices=voice_summary,
                        accents=accent_summary,
                        multispeaker=multispeaker,
                        ssml_pause=ssml_pause,
                        characters=characters,
                        duration_s=duration_s,
                        latency_s=latency_s,
                        cost_per_hour=estimate_tts_cost_per_audio_hour(
                            characters, duration_s, unit_price
                        ),
                        rate_limits=_rate_limit_summary(provider),
                        audio_file=filename,
                    )
                )
                generated.append(
                    AudioSample(
                        source_provider=label,
                        sample=sample,
                        path=audio_path,
                        duration_s=duration_s,
                    )
                )
            except (OSError, TTSProviderError, ValueError) as exc:
                results.append(
                    TTSResult(
                        provider=label,
                        sample=sample.name,
                        status=f"Error: {exc}",
                        voices="—",
                        accents="—",
                        multispeaker=multispeaker,
                        ssml_pause=ssml_pause,
                        characters=None,
                        duration_s=None,
                        latency_s=None,
                        cost_per_hour=None,
                        rate_limits=_rate_limit_summary(provider),
                        audio_file="—",
                    )
                )
    return results, generated


def benchmark_asr(
    audio_samples: list[AudioSample],
    prices: dict[str, dict[str, float | None]],
) -> list[ASRResult]:
    providers: list[tuple[str, str, str, ASRProvider | None]] = [
        (
            "OpenAI Whisper API",
            "openai_whisper",
            "OPENAI_API_KEY",
            OpenAIWhisperProvider.from_env(),
        ),
        (
            "Google Cloud Speech-to-Text",
            "google_cloud_speech_to_text",
            "GOOGLE_CLOUD_ACCESS_TOKEN + GOOGLE_CLOUD_PROJECT",
            GoogleCloudSpeechToTextProvider.from_env(),
        ),
    ]
    results: list[ASRResult] = []
    for label, provider_id, env_name, provider in providers:
        if not audio_samples:
            results.append(
                ASRResult(
                    provider=label,
                    source_provider="—",
                    sample="—",
                    status="Not run: no TTS audio was generated",
                    wer=None,
                    word_timestamps="—",
                    latency_s=None,
                    cost_per_hour=None,
                    rate_limits="Not queried",
                )
            )
            continue
        for audio_sample in audio_samples:
            if provider is None:
                results.append(
                    ASRResult(
                        provider=label,
                        source_provider=audio_sample.source_provider,
                        sample=audio_sample.sample.name,
                        status=f"Skipped: {env_name} is not set",
                        wer=None,
                        word_timestamps="—",
                        latency_s=None,
                        cost_per_hour=None,
                        rate_limits="Not queried",
                    )
                )
                continue
            started = time.perf_counter()
            try:
                transcript = provider.transcribe(audio_sample.path, language="en")
            except (ASRProviderError, OSError, ValueError) as exc:
                results.append(
                    ASRResult(
                        provider=label,
                        source_provider=audio_sample.source_provider,
                        sample=audio_sample.sample.name,
                        status=f"Error: {exc}",
                        wer=None,
                        word_timestamps="—",
                        latency_s=None,
                        cost_per_hour=None,
                        rate_limits=_rate_limit_summary(provider),
                    )
                )
                continue
            latency_s = time.perf_counter() - started
            recognized_text = " ".join(segment.text for segment in transcript.segments)
            minute_price = prices.get(provider_id, {}).get("asr_usd_per_audio_minute")
            results.append(
                ASRResult(
                    provider=label,
                    source_provider=audio_sample.source_provider,
                    sample=audio_sample.sample.name,
                    status="Measured",
                    wer=word_error_rate(audio_sample.sample.reference_text, recognized_text),
                    word_timestamps=(
                        "Yes"
                        if any(segment.words for segment in transcript.segments)
                        else "Not returned"
                    ),
                    latency_s=latency_s,
                    cost_per_hour=estimate_asr_cost_per_audio_hour(minute_price),
                    rate_limits=_rate_limit_summary(provider),
                )
            )
    return results


def parse_voice_selection(value: str) -> tuple[str, list[str]]:
    """Parse one --voices value as a provider ID and comma-separated voice IDs."""
    provider_id, separator, raw_voice_ids = value.partition("=")
    allowed_providers = {candidate[1] for candidate in TTS_CANDIDATES}
    voice_ids = [voice_id.strip() for voice_id in raw_voice_ids.split(",")]
    if (
        not separator
        or provider_id not in allowed_providers
        or not voice_ids
        or any(not voice_id for voice_id in voice_ids)
    ):
        raise argparse.ArgumentTypeError(
            "--voices must be provider=id,id using a configured TTS provider"
        )
    return provider_id, voice_ids


def _markdown_cell(value: object) -> str:
    return str(value).replace("|", r"\|").replace("\r", " ").replace("\n", " ")


def _format_number(value: float | int | None, suffix: str = "") -> str:
    return "—" if value is None else f"{value:.3f}{suffix}"


def _existing_listening_notes(markdown: str) -> dict[tuple[str, str], str]:
    notes: dict[tuple[str, str], str] = {}
    start = markdown.find(REPORT_START)
    end = markdown.find(REPORT_END)
    if start < 0 or end < start:
        return notes
    for line in markdown[start:end].splitlines():
        if not line.startswith("|"):
            continue
        cells = _split_markdown_row(line)
        if len(cells) == 14 and cells[0] != "Provider":
            notes[(cells[0], cells[1])] = cells[-1]
    return notes


def _split_markdown_row(line: str) -> list[str]:
    cells: list[str] = []
    current: list[str] = []
    index = 1
    content = line.strip()
    while index < len(content) - 1:
        char = content[index]
        if char == "\\" and index + 1 < len(content) - 1 and content[index + 1] == "|":
            current.append("|")
            index += 2
            continue
        if char == "|":
            cells.append("".join(current).strip())
            current.clear()
        else:
            current.append(char)
        index += 1
    cells.append("".join(current).strip())
    return cells


def render_report_section(
    tts_results: list[TTSResult],
    asr_results: list[ASRResult],
    existing_notes: dict[tuple[str, str], str] | None = None,
) -> str:
    notes = existing_notes or {}
    lines = [
        "### TTS comparison",
        "",
        (
            "| Provider | Sample | Status | Voices | Accents/languages | Multi-speaker support "
            "| SSML/pauses | Characters | Audio seconds | Latency seconds "
            "| Estimated USD/audio hour | Rate-limit evidence | Sample audio | Listening notes |"
        ),
        "|---|---|---|---|---|---|---|---:|---:|---:|---:|---|---|---|",
    ]
    for row in tts_results:
        values: tuple[object, ...] = (
            row.provider,
            row.sample,
            row.status,
            row.voices,
            row.accents,
            row.multispeaker,
            row.ssml_pause,
            row.characters if row.characters is not None else "—",
            _format_number(row.duration_s),
            _format_number(row.latency_s),
            _format_number(row.cost_per_hour),
            row.rate_limits,
            row.audio_file,
            notes.get((row.provider, row.sample), ""),
        )
        lines.append("| " + " | ".join(_markdown_cell(value) for value in values) + " |")
    lines.extend(
        [
            "",
            "### ASR comparison",
            "",
            (
                "| Provider | TTS source | Sample | Status | WER | Word timestamps "
                "| Latency seconds | Estimated USD/audio hour | Rate-limit evidence |"
            ),
            "|---|---|---|---|---:|---|---:|---:|---|",
        ]
    )
    for asr_result in asr_results:
        values = (
            asr_result.provider,
            asr_result.source_provider,
            asr_result.sample,
            asr_result.status,
            _format_number(asr_result.wer),
            asr_result.word_timestamps,
            _format_number(asr_result.latency_s),
            _format_number(asr_result.cost_per_hour),
            asr_result.rate_limits,
        )
        lines.append("| " + " | ".join(_markdown_cell(value) for value in values) + " |")
    return "\n".join(lines)


def update_report(path: Path, tts_results: list[TTSResult], asr_results: list[ASRResult]) -> None:
    markdown = path.read_text(encoding="utf-8")
    if REPORT_START not in markdown or REPORT_END not in markdown:
        raise ValueError(f"Report {path} is missing benchmark section markers")
    notes = _existing_listening_notes(markdown)
    section = render_report_section(tts_results, asr_results, notes)
    pattern = re.compile(
        re.escape(REPORT_START) + r".*?" + re.escape(REPORT_END),
        flags=re.DOTALL,
    )
    updated = pattern.sub(
        lambda _: f"{REPORT_START}\n{section}\n{REPORT_END}",
        markdown,
        count=1,
    )
    path.write_text(updated, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prices", type=Path, default=PRICE_FILE)
    parser.add_argument("--samples", type=Path, default=SAMPLE_DIR)
    parser.add_argument(
        "--voices",
        action="append",
        type=parse_voice_selection,
        default=[],
        metavar="PROVIDER=ID[,ID...]",
        help="Select TTS voice IDs for a provider; repeat to select multiple providers",
    )
    parser.add_argument(
        "--audio-dir",
        type=Path,
        default=Path(tempfile.gettempdir()) / "agentic-ielts-tts-asr",
    )
    parser.add_argument("--report", type=Path, default=REPORT_FILE)
    args = parser.parse_args()

    prices = load_price_table(args.prices)
    samples = load_samples(args.samples)
    voice_selections: dict[str, list[str]] = {}
    for provider_id, voice_ids in args.voices:
        if provider_id in voice_selections:
            parser.error(f"--voices may be provided only once per provider: {provider_id}")
        voice_selections[provider_id] = voice_ids
    tts_results, audio_samples = benchmark_tts(
        samples, prices, args.audio_dir, voice_selections=voice_selections
    )
    asr_results = benchmark_asr(audio_samples, prices)
    update_report(args.report, tts_results, asr_results)
    print(f"Updated benchmark report: {args.report}")
    print(f"Audio samples (when generated): {args.audio_dir}")


if __name__ == "__main__":
    main()
