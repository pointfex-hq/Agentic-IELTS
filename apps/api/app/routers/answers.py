from uuid import UUID

from fastapi import APIRouter

from app.deps import Db, Now, UserId
from app.schemas.http import AnswerUpsert, BatchAnswerUpsert, SavedAnswer
from app.services.answers import save_answers

router = APIRouter(tags=["attempts"])


@router.put("/attempts/{id}/answers/{question_id}", response_model=SavedAnswer)
def save_answer(
    id: UUID, question_id: UUID, payload: AnswerUpsert, db: Db, user_id: UserId, now: Now
) -> SavedAnswer:
    [row] = save_answers(db, user_id, id, [(question_id, payload.response)], now)
    return SavedAnswer.model_validate(row)


@router.put("/attempts/{id}/answers", response_model=list[SavedAnswer])
def autosave(
    id: UUID, payload: BatchAnswerUpsert, db: Db, user_id: UserId, now: Now
) -> list[SavedAnswer]:
    items = [(item.question_id, item.response) for item in payload.answers]
    return [SavedAnswer.model_validate(row) for row in save_answers(db, user_id, id, items, now)]
