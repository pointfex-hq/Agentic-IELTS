from collections.abc import Callable
from datetime import timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path

from app.deps import Db, Now, UserId
from app.errors import UnimplementedRouteError
from app.schemas.http import SignedAudio
from app.services import modes, sessions

router = APIRouter(tags=["audio"])

AUDIO_URL_TTL = timedelta(minutes=15)  # MASTER_CONTEXT §13

Signer = Callable[[str], SignedAudio]


def audio_signer() -> Signer:
    # TODO(L-10): return the HMAC / S3-presign signer from the audio storage module.
    # Until then the route answers 501 and no play is consumed (the transaction rolls back).
    raise UnimplementedRouteError


@router.get("/attempts/{id}/sections/{n}/audio", response_model=SignedAudio)
def audio_url(
    id: UUID,
    n: Annotated[int, Path(ge=1, le=4)],
    db: Db,
    user_id: UserId,
    now: Now,
    sign: Annotated[Signer, Depends(audio_signer)],
) -> SignedAudio:
    attempt = sessions.owned_attempt(db, user_id, id)
    return modes.issue_audio(db, attempt, n, now, sign)
