from fastapi import APIRouter

from app.deps import Db, UserId
from app.schemas.http import ProgressSummary, Recommendation
from app.services.progress import progress_summary
from app.services.recommendation import Tips, recommend

router = APIRouter(tags=["progress"])


@router.get("/me/progress", response_model=ProgressSummary)
def progress(db: Db, user: UserId) -> ProgressSummary:
    return progress_summary(db, user)


@router.get("/me/recommendations", response_model=list[Recommendation])
def recommendations(db: Db, user: UserId, tips: Tips) -> list[Recommendation]:
    """Up to 3 practice sets (single sections) the learner has not attempted, for their
    weakest question type, with a short tip. Empty when every published set is attempted."""
    return recommend(db, user, tips)
