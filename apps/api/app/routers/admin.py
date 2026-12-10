import json
import os
from secrets import compare_digest
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Body, Depends, Header

from app.deps import Db
from app.errors import ApiError, ErrorCode, UnimplementedRouteError
from app.routers.audio_files import get_audio_store
from app.schemas.http import Reject
from listening_core.audio_store import AudioStore, audio_key
from listening_core.schemas.question_bank import Question

router = APIRouter(tags=["admin"])


def require_admin_key(
    x_admin_key: Annotated[str | None, Header(alias="X-Admin-Key")] = None,
) -> None:
    # TODO(L-21): replace with deps.require_admin when merged, before the two drift.
    # Compare bytes: compare_digest raises TypeError on non-ASCII ``str`` input.
    expected = os.environ.get("ADMIN_API_KEY", "").strip()
    if not expected or x_admin_key is None:
        raise ApiError(403, ErrorCode.FORBIDDEN)
    if not compare_digest(x_admin_key.encode("utf-8"), expected.encode("utf-8")):
        raise ApiError(403, ErrorCode.FORBIDDEN)


@router.get("/admin/questions", response_model=list[Question])
def questions() -> list[Question]:
    raise UnimplementedRouteError


@router.patch("/admin/questions", response_model=Question)
def update_question(payload: Question) -> Question:
    raise UnimplementedRouteError


@router.post("/admin/questions/{id}/approve", response_model=Question)
def approve(id: UUID) -> Question:
    raise UnimplementedRouteError


@router.post("/admin/questions/{id}/reject", response_model=Question)
def reject(id: UUID, payload: Reject) -> Question:
    raise UnimplementedRouteError


@router.post("/admin/audio", response_model=None)
def upload_audio(
    payload: Annotated[bytes, Body(media_type="application/octet-stream")],
    db: Db,
    store: Annotated[AudioStore, Depends(get_audio_store)],
    _authorized: Annotated[None, Depends(require_admin_key)],
) -> None:
    """Store an uploaded MP3 and create its ``audios`` row.

    The body is raw audio bytes (L-04 contract), so metadata that cannot be derived
    from the bytes stays neutral: ``duration_s=0.0``, ``source='tts'``,
    ``qa_status='pending'``. The content pipeline later fills the real values.
    """
    if not payload:
        raise ApiError(422, ErrorCode.INVALID_REQUEST)
    audio_id = uuid4()
    key = audio_key(audio_id)
    # Write the object first: a failed insert leaves an orphaned file (harmless),
    # while the reverse order would leave a row pointing at missing audio.
    store.put(key, payload, "audio/mpeg")
    db.execute(
        """INSERT INTO audios (id, storage_key, duration_s, source, speakers, qa_status)
        VALUES (%s, %s, %s, %s, %s, %s)""",
        (audio_id, key, 0.0, "tts", json.dumps([]), "pending"),
    )
