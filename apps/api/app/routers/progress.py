from fastapi import APIRouter

from app.deps import Db, UserId
from app.errors import UnimplementedRouteError
from app.schemas.http import ProgressSummary, Recommendation
from app.services.progress import progress_summary

router = APIRouter(tags=["progress"])


@router.get("/me/progress", response_model=ProgressSummary)
def progress(db: Db, user: UserId) -> ProgressSummary:
    return progress_summary(db, user)


@router.get("/me/recommendations", response_model=list[Recommendation])
def recommendations() -> list[Recommendation]:
    raise UnimplementedRouteError
