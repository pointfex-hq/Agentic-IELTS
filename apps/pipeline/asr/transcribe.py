"""Audio in, word-timestamped ``Transcript`` out (L-09).

The provider comes from ``ASR_PROVIDER`` and ``ASR_API_KEY`` (MASTER_CONTEXT §13) or from the
caller. Its reply is cleaned up: one segment per sentence, every word with a time, times in
order. Try it on one file (this calls the configured provider):

    uv run --directory apps/pipeline python -m asr.transcribe recording.mp3 > transcript.json
"""

import argparse
import math
import os
import re
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from uuid import UUID

from listening_core.schemas.transcript import Transcript, Word

from .align import align_words, timed_segments
from .base import (
    ASRProvider,
    ASRProviderError,
    GoogleCloudSpeechToTextProvider,
    OpenAIWhisperProvider,
)

# MASTER_CONTEXT §13 names the key ASR_API_KEY; each provider also reads its own variable.
_PROVIDER_KEYS = {
    OpenAIWhisperProvider.name: "OPENAI_API_KEY",
    GoogleCloudSpeechToTextProvider.name: "GOOGLE_CLOUD_ACCESS_TOKEN",
}
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")


def asr_provider_from_env(env: Mapping[str, str] | None = None) -> ASRProvider | None:
    """The provider named by ``ASR_PROVIDER``, or None when it is not set.

    An ``OPENAI_API_KEY`` alone does not turn ASR on: it may be there for the LLM, and every
    transcription is paid for.
    """
    source = dict(os.environ if env is None else env)
    name = source.get("ASR_PROVIDER", "").strip()
    if not name:
        return None
    key_name = _PROVIDER_KEYS.get(name)
    if key_name is None:
        raise ValueError(
            f"Unsupported ASR_PROVIDER {name!r}; expected one of {', '.join(_PROVIDER_KEYS)}"
        )
    shared_key = source.get("ASR_API_KEY", "").strip()
    if shared_key and not source.get(key_name, "").strip():
        source[key_name] = shared_key
    provider: ASRProvider | None
    if name == OpenAIWhisperProvider.name:
        provider = OpenAIWhisperProvider.from_env(source)
    else:
        provider = GoogleCloudSpeechToTextProvider.from_env(source)
    if provider is None:
        extra = " and GOOGLE_CLOUD_PROJECT" if key_name.startswith("GOOGLE") else ""
        raise ValueError(f"Set ASR_API_KEY (or {key_name}){extra} for ASR_PROVIDER={name}")
    return provider


def transcribe(
    audio_path: Path,
    *,
    provider: ASRProvider | None = None,
    audio_id: UUID | None = None,
    language: str = "en",
) -> Transcript:
    """Transcribe one file. Raises ``ASRProviderError`` when the reply has no timed words."""
    selected = provider or asr_provider_from_env()
    if selected is None:
        raise ValueError("No ASR provider is configured: set ASR_PROVIDER and ASR_API_KEY")
    if (
        selected.name == GoogleCloudSpeechToTextProvider.name
        and audio_path.suffix.lower() != ".wav"
    ):
        with tempfile.TemporaryDirectory(prefix="asr-") as directory:
            wav_path = _convert_to_wav(audio_path, Path(directory) / "audio.wav")
            raw = selected.transcribe(wav_path, language)
    else:
        raw = selected.transcribe(audio_path, language)
    return _clean(raw, audio_id or raw.audio_id, selected.name)


def _convert_to_wav(audio_path: Path, wav_path: Path) -> Path:
    """The Google adapter only reads WAV; stored section audio is MP3."""
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error", "-nostdin", "-i", str(audio_path),
                "-ac", "1", "-ar", "16000", str(wav_path),
            ],
            check=True,
            capture_output=True,
        )  # fmt: skip
    except FileNotFoundError as exc:
        raise ASRProviderError("converting audio for ASR needs ffmpeg on PATH") from exc
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode("utf-8", errors="replace").strip()
        raise ASRProviderError(f"ffmpeg could not read {audio_path.name}: {detail}") from exc
    return wav_path


def _clean(raw: Transcript, audio_id: UUID, provider: str) -> Transcript:
    """Split the reply into sentences and give each its own timed words.

    The recognised words are aligned with the recognised text, because providers return the
    words without the punctuation that the text has.
    """
    speakers: list[str] = []
    texts: list[str] = []
    heard: list[Word] = []
    for segment in raw.segments:
        sentences = [part for part in _SENTENCE_BREAK.split(segment.text.strip()) if part]
        texts += sentences
        speakers += [segment.speaker.strip() or "unknown"] * len(sentences)
        heard += segment.words
    heard = _ordered(heard, provider)
    if not heard or not any(char.isalnum() for text in texts for char in text):
        raise ASRProviderError(f"{provider} returned no words with timestamps")
    return Transcript(
        audio_id=audio_id,
        source="asr",
        segments=timed_segments(speakers, texts, align_words(texts, heard).words),
    )


def _ordered(words: Sequence[Word], provider: str) -> list[Word]:
    """Providers can return slightly overlapping or empty words: make the times increase."""
    ordered: list[Word] = []
    previous_s = 0.0
    for word in words:
        if not (math.isfinite(word.start_s) and math.isfinite(word.end_s)):
            raise ASRProviderError(f"{provider} returned an invalid word timestamp")
        if not any(char.isalnum() for char in word.w):
            continue
        start_s = max(word.start_s, previous_s)
        end_s = max(word.end_s, start_s)
        ordered.append(Word(w=word.w.strip(), start_s=start_s, end_s=end_s))
        previous_s = end_s
    return ordered


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Transcribe one audio file to JSON.")
    parser.add_argument("audio", type=Path)
    args = parser.parse_args(argv)
    try:
        transcript = transcribe(args.audio)
    except (ASRProviderError, OSError, ValueError) as exc:
        parser.exit(1, f"asr: {exc}\n")
    print(transcript.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
