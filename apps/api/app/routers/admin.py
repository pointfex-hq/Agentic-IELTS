from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body

from app.errors import UnimplementedRouteError
from app.schemas.http import Reject
from listening_core.schemas.question_bank import Question

router = APIRouter(tags=["admin"])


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
def upload_audio(payload: Annotated[bytes, Body(media_type="application/octet-stream")]) -> None:
    raise UnimplementedRouteError
