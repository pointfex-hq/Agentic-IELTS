from uuid import UUID

from fastapi import APIRouter

from app.errors import UnimplementedRouteError
from app.schemas.http import CatalogItem, TestDetail

router = APIRouter(tags=["tests"])


@router.get("/tests", response_model=list[CatalogItem])
def catalog() -> list[CatalogItem]:
    raise UnimplementedRouteError


@router.get("/tests/{id}", response_model=TestDetail)
def test_detail(id: UUID) -> TestDetail:
    raise UnimplementedRouteError
