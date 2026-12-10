from uuid import UUID

from fastapi import APIRouter

from app.errors import UnimplementedRouteError
from app.schemas.http import Feedback, Result, SubmitResult

router = APIRouter(tags=["results"])


@router.post("/attempts/{id}/submit", response_model=SubmitResult)
def submit(id: UUID) -> SubmitResult:
    raise UnimplementedRouteError


@router.get("/attempts/{id}/result", response_model=Result)
def result(id: UUID) -> Result:
    raise UnimplementedRouteError


@router.get("/attempts/{id}/feedback", response_model=Feedback)
def feedback(id: UUID) -> Feedback:
    raise UnimplementedRouteError
