from uuid import UUID

from fastapi import APIRouter

from app.errors import UnimplementedRouteError
from app.schemas.http import SignedAudio

router = APIRouter(tags=["audio"])


@router.get("/attempts/{id}/sections/{n}/audio", response_model=SignedAudio)
def audio_url(id: UUID, n: int) -> SignedAudio:
    raise UnimplementedRouteError
