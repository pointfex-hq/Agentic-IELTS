"""Pipeline node 5: build the section transcript from the TTS turn timings (§9).

The MVP transcript is ``script_aligned``: one segment per script turn, timed by
``synthesize_audio``, with no word timings. Word-level timings from ASR are L-09.
"""

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Protocol, Self
from uuid import UUID

from models import Script

from listening_core.schemas.transcript import Transcript
from listening_core.transcripts import transcript_from_turns

if TYPE_CHECKING:
    from synthesize_audio import SynthesizedAudio
else:
    from nodes.synthesize_audio import SynthesizedAudio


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

    def model_copy(
        self, *, update: Mapping[str, Any] | None = None, deep: bool = False
    ) -> Self: ...


def transcribe_align[StateT: AlignState](state: StateT) -> StateT:
    """Set ``state.transcript`` from the script and the timings ``synthesize_audio`` kept."""
    if state.script is None:
        raise ValueError("transcribe_align needs state.script")
    if state.audio_id is None or state.audio is None:
        raise ValueError("transcribe_align needs state.audio_id and state.audio (synthesize_audio)")
    transcript = transcript_from_turns(state.script, state.audio, audio_id=state.audio_id)
    return state.model_copy(update={"transcript": transcript})
