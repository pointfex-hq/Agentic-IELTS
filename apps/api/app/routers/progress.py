from fastapi import APIRouter

from app.errors import UnimplementedRouteError
from app.schemas.http import ProgressSummary, Recommendation

router = APIRouter(tags=["progress"])


@router.get("/me/progress", response_model=ProgressSummary)
def progress() -> ProgressSummary:
    raise UnimplementedRouteError


@router.get("/me/recommendations", response_model=list[Recommendation])
def recommendations() -> list[Recommendation]:
    raise UnimplementedRouteError
