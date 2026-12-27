from uuid import UUID

from fastapi import APIRouter

from app.deps import Db, UserId
from app.schemas.http import CatalogItem, ExamType, Module, TestDetail
from app.services import sessions

router = APIRouter(tags=["tests"])


@router.get("/tests", response_model=list[CatalogItem])
def catalog(
    db: Db,
    user_id: UserId,
    module: Module = "listening",
    exam_type: ExamType | None = None,
) -> list[CatalogItem]:
    rows = sessions.catalog(db, module=module, exam_type=exam_type)
    return [CatalogItem.model_validate(row) for row in rows]


@router.get("/tests/{id}", response_model=TestDetail)
def test_detail(id: UUID, db: Db, user_id: UserId) -> TestDetail:
    return TestDetail.model_validate(sessions.test_detail(db, id))
