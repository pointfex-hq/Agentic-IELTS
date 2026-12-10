from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path

from app.deps import Db, Now, UserId
from app.errors import UnimplementedRouteError
from app.schemas.http import (
    AnswerUpsert,
    AttemptSection,
    AttemptState,
    BatchAnswerUpsert,
    SavedAnswer,
    StartAttempt,
)
from app.services import sessions

router = APIRouter(tags=["attempts"])


@router.post("/attempts", response_model=AttemptState)
def start_attempt(payload: StartAttempt, db: Db, user_id: UserId) -> AttemptState:
    attempt_id = sessions.start_attempt(
        db, user_id, payload.test_id, payload.mode, payload.section_nos
    )
    return AttemptState.model_validate(sessions.attempt_state(db, user_id, attempt_id))


@router.get("/attempts/{id}", response_model=AttemptState)
def get_attempt(id: UUID, db: Db, user_id: UserId) -> AttemptState:
    return AttemptState.model_validate(sessions.attempt_state(db, user_id, id))


@router.post("/attempts/{id}/sections/{n}/start", response_model=AttemptSection)
def start_section(
    id: UUID, n: Annotated[int, Path(ge=1, le=4)], db: Db, user_id: UserId, now: Now
) -> AttemptSection:
    sessions.start_section(db, user_id, id, n, now)
    return AttemptSection.model_validate(sessions.section_state(db, user_id, id, n))


@router.put("/attempts/{id}/answers/{question_id}", response_model=SavedAnswer)
def save_answer(id: UUID, question_id: UUID, payload: AnswerUpsert) -> SavedAnswer:
    raise UnimplementedRouteError


@router.put("/attempts/{id}/answers", response_model=list[SavedAnswer])
def autosave(id: UUID, payload: BatchAnswerUpsert) -> list[SavedAnswer]:
    raise UnimplementedRouteError
