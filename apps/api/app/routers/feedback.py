"""Feedback polling route (MASTER_CONTEXT §7, §11; L-29)."""

from uuid import UUID

from fastapi import APIRouter

from app.deps import Db, UserId
from app.schemas.http import Feedback
from app.services.feedback.worker import read_feedback

# Same tag as before the route moved out of results.py, so the OpenAPI contract is unchanged.
router = APIRouter(tags=["results"])


# Explanations for the wrong and blank answers of the owner's submitted attempt. The client
# polls until status is "ready". (A comment, not a docstring: a docstring would change OpenAPI.)
@router.get("/attempts/{id}/feedback", response_model=Feedback)
def feedback(id: UUID, db: Db, user: UserId) -> Feedback:
    return read_feedback(db, user, id)
