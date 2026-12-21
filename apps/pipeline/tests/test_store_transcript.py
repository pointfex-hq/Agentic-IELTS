from collections.abc import Callable, Iterator
from functools import partial
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from pydantic import BaseModel
from sqlalchemy import Connection
from sqlalchemy.orm import Session

from listening_core.db.models import Audio
from listening_core.db.session import database_engine
from listening_core.schemas.transcript import Segment, Transcript
from listening_core.transcripts import load_transcript

_NODE_PATH = Path(__file__).resolve().parents[1] / "nodes" / "store_transcript.py"
_spec = spec_from_file_location("store_transcript", _NODE_PATH)
assert _spec is not None and _spec.loader is not None
_node = module_from_spec(_spec)
_spec.loader.exec_module(_node)
store_transcript = _node.store_transcript

_AUDIO_ID = UUID("00000000-0000-4000-8000-000000000011")


class _State(BaseModel):
    """The §9 GenerationState fields this node uses (GenerationState is not defined yet)."""

    section_no: int = 1
    audio_id: UUID | None = None
    transcript: Transcript | None = None


def _transcript(audio_id: UUID) -> Transcript:
    return Transcript(
        audio_id=audio_id,
        source="script_aligned",
        segments=[
            Segment(start_s=0.0, end_s=2.5, speaker="Maya", text="Good morning.", words=[]),
            Segment(start_s=3.0, end_s=6.0, speaker="Elliot", text="Hello there.", words=[]),
        ],
    )


def _no_session() -> Session:
    raise AssertionError("the node must not open a session for invalid state")


@pytest.fixture
def connection() -> Iterator[Connection]:
    command.upgrade(Config("apps/api/alembic.ini"), "head")
    engine = database_engine()
    with engine.connect() as connection:
        outer = connection.begin()
        try:
            yield connection
        finally:
            outer.rollback()
    engine.dispose()


def _sessions(connection: Connection) -> Callable[[], Session]:
    # Commits inside the node release a savepoint; the fixture rolls everything back.
    return partial(Session, bind=connection, join_transaction_mode="create_savepoint")


def test_store_transcript_saves_and_attaches_the_stored_transcript(
    connection: Connection,
) -> None:
    with _sessions(connection)() as session:
        audio = Audio(
            storage_key="tests/store-transcript.wav",
            duration_s=6.0,
            source="tts",
            speakers=[],
            qa_status="pending",
        )
        session.add(audio)
        session.commit()
        audio_id = audio.id
    state = _State(audio_id=audio_id, transcript=_transcript(audio_id))

    result = store_transcript(state, session_factory=_sessions(connection))

    assert result.transcript == _transcript(audio_id)
    assert result.section_no == 1
    with _sessions(connection)() as session:
        assert load_transcript(session, audio_id) == _transcript(audio_id)


@pytest.mark.parametrize(
    ("state", "message"),
    [
        (_State(transcript=_transcript(_AUDIO_ID)), "audio_id"),
        (_State(audio_id=_AUDIO_ID), "transcript"),
    ],
)
def test_store_transcript_requires_audio_id_and_transcript(state: _State, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        store_transcript(state, session_factory=_no_session)
