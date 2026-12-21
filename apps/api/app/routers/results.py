from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Path

from app.deps import Db, UserId
from app.schemas.http import Result, SectionTranscript, SubmitResult
from app.services.feedback.worker import BackgroundFeedbackQueue, default_lang
from app.services.feedback_queue import FeedbackQueue
from app.services.review import section_transcript
from app.services.scoring import Grader, grade_rows, stored_result, submit_locked

router = APIRouter(tags=["results"])


def grader() -> Grader:
    return grade_rows


def feedback_queue() -> FeedbackQueue:
    return BackgroundFeedbackQueue()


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
        background.add_task(queue.enqueue, id, default_lang())
    return SubmitResult.model_validate(summary.model_dump(exclude={"questions"}))


@router.get("/attempts/{id}/result", response_model=Result)
def result(id: UUID, db: Db, user: UserId) -> Result:
    return stored_result(db, user, id)


# The full transcript of one section, for the feedback page. Only after submit (it holds the
# answers) and only for the attempt's own sections. (A comment, not a docstring: a docstring
# would change OpenAPI.)
@router.get("/attempts/{id}/sections/{n}/transcript", response_model=SectionTranscript)
def transcript(
    id: UUID, n: Annotated[int, Path(ge=1, le=4)], db: Db, user: UserId
) -> SectionTranscript:
    return section_transcript(db, user, id, n)
