"""Check one stored audio file and save the result on its ``audios`` row (L-12)."""

import shutil
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, Self
from uuid import UUID

from qa.audio_qa import DEFAULT_LIMITS, QALimits, QAReport, qa_audio
from sqlalchemy import select
from sqlalchemy.orm import Session

from listening_core.audio_store import AudioStore, audio_store_from_env
from listening_core.db.models import Audio, Section
from listening_core.transcripts import load_transcript

if TYPE_CHECKING:
    from plan_section import target_duration_s
else:
    from nodes.plan_section import target_duration_s


class AudioQAState(Protocol):
    """The GenerationState fields this node reads and writes."""

    @property
    def section_no(self) -> int: ...

    @property
    def audio_id(self) -> UUID | None: ...

    def model_copy(
        self, *, update: Mapping[str, Any] | None = None, deep: bool = False
    ) -> Self: ...


def check_stored_audio(
    audio_id: UUID,
    *,
    session_factory: Callable[[], Session],
    store: AudioStore | None = None,
    section_no: int | None = None,
    limits: QALimits = DEFAULT_LIMITS,
) -> QAReport:
    """Run the checks on ``audio_id`` and set ``loudness_lufs``, ``qa_status``, ``qa_report``.

    Without ``section_no``, the section that uses the audio gives the target duration. The
    duration is not checked when no section uses the audio, or sections of different numbers do.
    """
    with session_factory() as session:
        record = session.get(Audio, audio_id)
        if record is None:
            raise LookupError(f"no audio with id {audio_id}")
        key = record.storage_key
        transcript = load_transcript(session, audio_id)
        numbers = set(
            session.scalars(select(Section.section_no).where(Section.audio_id == audio_id))
        )
    if section_no is None and len(numbers) == 1:
        section_no = numbers.pop()
    target_s = None if section_no is None else target_duration_s(section_no)

    selected_store = store or audio_store_from_env()
    if not selected_store.exists(key):
        raise LookupError(f"audio {audio_id} has no file {key} in the audio store")
    with tempfile.TemporaryDirectory(prefix="audio-qa-") as directory:
        path = Path(directory) / f"audio{Path(key).suffix}"
        with selected_store.open(key) as source, path.open("wb") as target:
            shutil.copyfileobj(source, target)
        report = qa_audio(path, transcript, target_duration_s=target_s, limits=limits)

    with session_factory() as session, session.begin():
        record = session.get_one(Audio, audio_id)
        record.loudness_lufs = report.loudness_lufs
        record.qa_status = report.status
        record.qa_report = report.model_dump(mode="json")
    return report


def audio_qa[StateT: AudioQAState](
    state: StateT,
    *,
    session_factory: Callable[[], Session],
    store: AudioStore | None = None,
) -> StateT:
    """Pipeline node: a clip that fails the checks sends the run to ``needs_human``.

    Run it after ``store_transcript``, so the speaking rate can be checked, and before
    ``generate_questions``, so no LLM call is paid for questions on bad audio.
    """
    if state.audio_id is None:
        raise ValueError("audio_qa needs state.audio_id (set by synthesize_audio)")
    report = check_stored_audio(
        state.audio_id, session_factory=session_factory, store=store, section_no=state.section_no
    )
    return state if report.status == "pass" else state.model_copy(update={"status": "needs_human"})
