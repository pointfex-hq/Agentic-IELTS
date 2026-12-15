"""Feedback polling route (MASTER_CONTEXT §7, §11; L-29)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query

from app.deps import Db, Now, UserId
from app.routers.results import feedback_queue
from app.schemas.http import Feedback
from app.services.feedback.worker import default_lang, read_feedback
from app.services.feedback_queue import FeedbackLang, FeedbackQueue

# Same tag as before the route moved out of results.py, so the OpenAPI contract is unchanged.
router = APIRouter(tags=["results"])

LangQuery = Query(
    description=(
        "Explanation language: en or bn. Defaults to FEEDBACK_DEFAULT_LANG (en). The first "
        "request in a language starts its explanations; poll until status is ready."
    )
)


# Explanations for the wrong and blank answers of the owner's submitted attempt, in the
# requested language. The client polls until status is "ready". If no live job owns an
# unfinished answer (the job died, or nobody has asked for this language yet), the poll starts
# one. (A comment, not a docstring: a docstring would change OpenAPI.)
@router.get("/attempts/{id}/feedback", response_model=Feedback)
def feedback(
    id: UUID,
    db: Db,
    user: UserId,
    now: Now,
    background: BackgroundTasks,
    queue: Annotated[FeedbackQueue, Depends(feedback_queue)],
    lang: Annotated[FeedbackLang | None, LangQuery] = None,
) -> Feedback:
    submit_lang = default_lang()
    chosen = lang or submit_lang
    read = read_feedback(db, user, id, now, chosen, submit_lang=submit_lang)
    if read.stale:
        background.add_task(queue.enqueue, id, chosen)
    return read.feedback
