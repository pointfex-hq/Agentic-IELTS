from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path

from app.deps import Db, Now, UserId
from app.schemas.http import (
    AttemptSection,
    AttemptState,
    StartAttempt,
)
from app.services import sessions

router = APIRouter(tags=["attempts"])


@router.post("/attempts", response_model=AttemptState)
def start_attempt(payload: StartAttempt, db: Db, user_id: UserId, now: Now) -> AttemptState:
    attempt_id = sessions.start_attempt(
        db, user_id, payload.test_id, payload.mode, payload.section_nos, now=now
    )
    return AttemptState.model_validate(sessions.attempt_state(db, user_id, attempt_id, now=now))


@router.get("/attempts/{id}", response_model=AttemptState)
def get_attempt(id: UUID, db: Db, user_id: UserId, now: Now) -> AttemptState:
    return AttemptState.model_validate(sessions.attempt_state(db, user_id, id, now=now))


@router.post("/attempts/{id}/sections/{n}/start", response_model=AttemptSection)
def start_section(
    id: UUID, n: Annotated[int, Path(ge=1, le=4)], db: Db, user_id: UserId, now: Now
) -> AttemptSection:
    sessions.start_section(db, user_id, id, n, now)
    return AttemptSection.model_validate(sessions.section_state(db, user_id, id, n, now=now))
