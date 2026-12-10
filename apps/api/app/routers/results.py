from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends

from app.deps import Db, UserId
from app.errors import UnimplementedRouteError
from app.schemas.http import Feedback, Result, SubmitResult
from app.services.feedback_queue import FeedbackQueue, NoopFeedbackQueue
from app.services.scoring import Grader, grade_rows, stored_result, submit_locked

router = APIRouter(tags=["results"])


def grader() -> Grader:
    return grade_rows


def feedback_queue() -> FeedbackQueue:
    return NoopFeedbackQueue()


@router.post("/attempts/{id}/submit", response_model=SubmitResult)
def submit(
    id: UUID,
    db: Db,
    user: UserId,
    background: BackgroundTasks,
    grade: Annotated[Grader, Depends(grader)],
    queue: Annotated[FeedbackQueue, Depends(feedback_queue)],
) -> SubmitResult:
    _, created = submit_locked(db, user, id, grade)
    summary = stored_result(db, user, id)
    if created:
        # Db is function-scoped. Background tasks run only after commit and response.
        background.add_task(queue.enqueue, id)
    return SubmitResult.model_validate(summary.model_dump(exclude={"questions"}))


@router.get("/attempts/{id}/result", response_model=Result)
def result(id: UUID, db: Db, user: UserId) -> Result:
    return stored_result(db, user, id)


@router.get("/attempts/{id}/feedback", response_model=Feedback)
def feedback(id: UUID) -> Feedback:
    raise UnimplementedRouteError
