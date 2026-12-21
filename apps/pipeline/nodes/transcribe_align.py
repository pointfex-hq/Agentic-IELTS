"""Pipeline node 5: build the section transcript (§9).

TTS audio: the script and the turn timings are known, so the transcript is ``script_aligned``
with one segment per turn. With an ASR provider (``ASR_PROVIDER``) every word gets a time too
(L-09); without one, ``words`` stays empty. A real recording has no script: it is only
transcribed (``asr``) and flagged ``needs_transcript_review``.
"""

import logging
import shutil
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, Self
from uuid import UUID

from asr.align import align_to_script, share_time
from asr.base import ASRProvider, ASRProviderError
from asr.transcribe import asr_provider_from_env, transcribe
from models import Script

from listening_core.audio_store import AudioStore, audio_key, audio_store_from_env
from listening_core.schemas.transcript import Segment, Transcript, Word
from listening_core.transcripts import transcript_from_turns

if TYPE_CHECKING:
    from synthesize_audio import SynthesizedAudio
else:
    from nodes.synthesize_audio import SynthesizedAudio

logger = logging.getLogger(__name__)


class AlignState(Protocol):
    """The GenerationState fields this node reads and writes."""

    @property
    def script(self) -> Script | None: ...

    @property
    def audio_id(self) -> UUID | None: ...

    @property
    def audio(self) -> SynthesizedAudio | None: ...

    @property
    def transcript(self) -> Transcript | None: ...

    @property
    def needs_transcript_review(self) -> bool: ...

    def model_copy(
        self, *, update: Mapping[str, Any] | None = None, deep: bool = False
    ) -> Self: ...


def transcribe_align[StateT: AlignState](
    state: StateT, *, asr: ASRProvider | None = None, store: AudioStore | None = None
) -> StateT:
    """Set ``state.transcript``. ``asr`` and ``store`` default to the configured ones."""
    if state.audio_id is None:
        raise ValueError("transcribe_align needs state.audio_id")
    provider = asr or asr_provider_from_env()
    if state.script is None:
        if provider is None:
            raise ValueError(
                "transcribe_align needs state.script, or ASR_PROVIDER to transcribe a recording"
            )
        heard = _transcribe_stored(state.audio_id, provider, store)
        return state.model_copy(update={"transcript": heard, "needs_transcript_review": True})

    if state.audio is None:
        raise ValueError("transcribe_align needs state.audio (set by synthesize_audio)")
    transcript = transcript_from_turns(state.script, state.audio, audio_id=state.audio_id)
    if provider is not None:
        transcript = _with_word_timings(transcript, state.script, provider, store)
    return state.model_copy(update={"transcript": transcript})


def _transcribe_stored(
    audio_id: UUID, provider: ASRProvider, store: AudioStore | None
) -> Transcript:
    selected_store = store or audio_store_from_env()
    with tempfile.TemporaryDirectory(prefix="asr-") as directory:
        path = Path(directory) / "audio.mp3"
        with selected_store.open(audio_key(audio_id)) as source, path.open("wb") as target:
            shutil.copyfileobj(source, target)
        return transcribe(path, provider=provider, audio_id=audio_id)


def _with_word_timings(
    transcript: Transcript, script: Script, provider: ASRProvider, store: AudioStore | None
) -> Transcript:
    """Add ASR word times. The measured turn times stay: they are exact, ASR times are not.

    When the ASR fails, the turn-level transcript is still right, so the run goes on with it.
    """
    try:
        heard = _transcribe_stored(transcript.audio_id, provider, store)
    except ASRProviderError as exc:
        logger.warning(
            "no word timings for audio=%s, keeping turn timings: %s", transcript.audio_id, exc
        )
        return transcript
    aligned = align_to_script(heard, script)
    segments = [
        turn.model_copy(update={"words": _inside(words.words, turn)})
        for turn, words in zip(transcript.segments, aligned.segments, strict=True)
    ]
    return transcript.model_copy(update={"segments": segments})


def _inside(words: list[Word], turn: Segment) -> list[Word]:
    """Keep word times within their turn. Empty (turn timing) when none of them fall in it."""

    def clamp(seconds: float) -> float:
        return min(max(seconds, turn.start_s), turn.end_s)

    return share_time(
        [Word(w=word.w, start_s=clamp(word.start_s), end_s=clamp(word.end_s)) for word in words]
    )
