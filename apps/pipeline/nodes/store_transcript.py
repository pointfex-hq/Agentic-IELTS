"""Pipeline node 6: persist the section transcript (MASTER_CONTEXT §9)."""

from collections.abc import Callable, Mapping
from typing import Any, Protocol, Self
from uuid import UUID

from sqlalchemy.orm import Session

from listening_core.schemas.transcript import Transcript
from listening_core.transcripts import load_transcript, save_transcript


class TranscriptState(Protocol):
    """The ``GenerationState`` fields (§9) this node reads and writes.

    GenerationState is not defined yet; any Pydantic state with these fields works.
    """

    @property
    def audio_id(self) -> UUID | None: ...

    @property
    def transcript(self) -> Transcript | None: ...

    def model_copy(
        self, *, update: Mapping[str, Any] | None = None, deep: bool = False
    ) -> Self: ...


def store_transcript[StateT: TranscriptState](
    state: StateT, *, session_factory: Callable[[], Session]
) -> StateT:
    """Save ``state.transcript`` for ``state.audio_id`` and attach the stored copy.

    Bind ``session_factory`` (for example a ``sessionmaker``) with ``functools.partial`` when
    adding the node to the graph. The save is committed before the node returns.
    """
    audio_id = state.audio_id
    transcript = state.transcript
    if audio_id is None:
        raise ValueError("store_transcript needs state.audio_id (set by synthesize_audio)")
    if transcript is None:
        raise ValueError("store_transcript needs state.transcript")
    with session_factory() as session, session.begin():
        save_transcript(session, audio_id, transcript)
        stored = load_transcript(session, audio_id)
    if stored is None:
        raise RuntimeError(f"The transcript for audio {audio_id} was not stored.")
    return state.model_copy(update={"transcript": stored})
