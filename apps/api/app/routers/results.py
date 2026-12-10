from uuid import UUID

from fastapi import APIRouter, Depends

from app.errors import UnimplementedRouteError
from app.schemas.http import Feedback, Result, SubmitResult
from app.security import limit_submission

router = APIRouter(tags=["results"])


@router.post(
    "/attempts/{id}/submit", response_model=SubmitResult, dependencies=[Depends(limit_submission)]
)
def submit(id: UUID) -> SubmitResult:
    raise UnimplementedRouteError


@router.get("/attempts/{id}/result", response_model=Result)
def result(id: UUID) -> Result:
    raise UnimplementedRouteError


@router.get("/attempts/{id}/feedback", response_model=Feedback)
def feedback(id: UUID) -> Feedback:
    raise UnimplementedRouteError
