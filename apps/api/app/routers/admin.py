"""Admin routes for the content review tool (MASTER_CONTEXT §7, §13).

Every route requires ``X-Admin-Key`` or an admin user. The review tool never talks to
PostgreSQL directly: it reads and edits the question bank through these endpoints.
"""

import json
from collections.abc import Callable
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Body, Depends

from app.deps import Db, require_admin
from app.errors import ApiError, ErrorCode
from app.routers.audio import Signer, audio_signer
from app.routers.audio_files import get_audio_store
from app.schemas.http import AdminAudioUpload, Module
from app.services import admin_questions
from app.services.admin_questions import (
    AdminPublication,
    AdminQuestionDetail,
    AdminQuestionPatch,
    AdminQuestionSummary,
    AdminRejectRequest,
)
from listening_core.audio_store import AudioStore, audio_key

router = APIRouter(tags=["admin"])

Authorized = Annotated[None, Depends(require_admin)]


def preview_audio_url(
    signer: Annotated[Signer, Depends(audio_signer)],
) -> Callable[[str], str]:
    """Adapt the shared audio signer to the admin service's ``key -> url`` callable."""

    def sign(key: str) -> str:
        return signer(key).url

    return sign


PreviewLink = Annotated[Callable[[str], str], Depends(preview_audio_url)]


@router.get("/admin/questions", response_model=list[AdminQuestionSummary])
def questions(
    db: Db,
    _authorized: Authorized,
    module: Module = "listening",
    status: str | None = None,
    test_id: UUID | None = None,
) -> list[AdminQuestionSummary]:
    """Review queue, optionally filtered by module, status and test."""
    return admin_questions.list_questions(db, module=module, status=status, test_id=test_id)


@router.get("/admin/questions/{id}", response_model=AdminQuestionDetail)
def question(
    id: UUID,
    db: Db,
    sign: PreviewLink,
    _authorized: Authorized,
) -> AdminQuestionDetail:
    """Full private view: key, evidence, validator report, transcript window, audio."""
    return admin_questions.question_detail(db, id, sign)


@router.patch("/admin/questions/{id}", response_model=AdminQuestionDetail)
def update_question(
    id: UUID,
    payload: AdminQuestionPatch,
    db: Db,
    sign: PreviewLink,
    _authorized: Authorized,
) -> AdminQuestionDetail:
    """Edit a question and re-validate its group schema."""
    return admin_questions.patch_question(db, id, payload, sign)


@router.post("/admin/questions/{id}/approve", response_model=AdminQuestionDetail)
def approve(
    id: UUID,
    db: Db,
    sign: PreviewLink,
    _authorized: Authorized,
) -> AdminQuestionDetail:
    """Approve after schema, evidence and validator checks (L-18 requirement 2)."""
    return admin_questions.approve_question(db, id, sign)


@router.post("/admin/questions/{id}/reject", response_model=AdminQuestionDetail)
def reject(
    id: UUID,
    payload: AdminRejectRequest,
    db: Db,
    sign: PreviewLink,
    _authorized: Authorized,
) -> AdminQuestionDetail:
    """Reject with one of the fixed reviewer reasons."""
    return admin_questions.reject_question(db, id, payload.reason, sign)


@router.post("/admin/tests/{id}/publish", response_model=AdminPublication)
def publish(id: UUID, db: Db, _authorized: Authorized) -> AdminPublication:
    """Publish a test when all 40 questions are approved."""
    return admin_questions.publish_test(db, id)


@router.post("/admin/audio", response_model=AdminAudioUpload)
def upload_audio(
    payload: Annotated[bytes, Body(media_type="application/octet-stream")],
    db: Db,
    store: Annotated[AudioStore, Depends(get_audio_store)],
    _authorized: Authorized,
) -> AdminAudioUpload:
    """Store an uploaded MP3 and create its ``audios`` row; return its id and storage key.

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
    return AdminAudioUpload(id=audio_id, storage_key=key)
