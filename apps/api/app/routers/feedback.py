"""Feedback polling route (MASTER_CONTEXT §7, §11; L-29)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends

from app.deps import Db, Now, UserId
from app.routers.results import feedback_queue
from app.schemas.http import Feedback
from app.services.feedback.worker import read_feedback
from app.services.feedback_queue import FeedbackQueue

# Same tag as before the route moved out of results.py, so the OpenAPI contract is unchanged.
router = APIRouter(tags=["results"])


# Explanations for the wrong and blank answers of the owner's submitted attempt. The client
# polls until status is "ready". If the job died (answers pending for too long), the poll
# runs it again. (A comment, not a docstring: a docstring would change OpenAPI.)
@router.get("/attempts/{id}/feedback", response_model=Feedback)
def feedback(
    id: UUID,
    db: Db,
    user: UserId,
    now: Now,
    background: BackgroundTasks,
    queue: Annotated[FeedbackQueue, Depends(feedback_queue)],
) -> Feedback:
    read = read_feedback(db, user, id, now)
    if read.stale:
        background.add_task(queue.enqueue, id)
    return read.feedback
