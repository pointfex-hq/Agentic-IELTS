from uuid import UUID

from fastapi import APIRouter

from app.errors import UnimplementedRouteError
from app.schemas.http import (
    AnswerUpsert,
    AttemptSection,
    AttemptState,
    BatchAnswerUpsert,
    SavedAnswer,
    StartAttempt,
)

router = APIRouter(tags=["attempts"])


@router.post("/attempts", response_model=AttemptState)
def start_attempt(payload: StartAttempt) -> AttemptState:
    raise UnimplementedRouteError


@router.get("/attempts/{id}", response_model=AttemptState)
def get_attempt(id: UUID) -> AttemptState:
    raise UnimplementedRouteError


@router.post("/attempts/{id}/sections/{n}/start", response_model=AttemptSection)
def start_section(id: UUID, n: int) -> AttemptSection:
    raise UnimplementedRouteError


@router.put("/attempts/{id}/answers/{question_id}", response_model=SavedAnswer)
def save_answer(id: UUID, question_id: UUID, payload: AnswerUpsert) -> SavedAnswer:
    raise UnimplementedRouteError


@router.put("/attempts/{id}/answers", response_model=list[SavedAnswer])
def autosave(id: UUID, payload: BatchAnswerUpsert) -> list[SavedAnswer]:
    raise UnimplementedRouteError
