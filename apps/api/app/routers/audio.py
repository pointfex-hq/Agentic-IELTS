from collections.abc import Callable
from datetime import timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path

from app.deps import Db, Now, UserId
from app.routers.audio_files import get_audio_store, get_audio_url_secret
from app.schemas.http import SignedAudio
from app.services import modes, sessions
from app.services.audio_urls import make_signed_url
from listening_core.audio_store import AudioStore

router = APIRouter(tags=["audio"])

AUDIO_URL_TTL = timedelta(minutes=15)  # MASTER_CONTEXT §13

Signer = Callable[[str], SignedAudio]


def audio_signer(
    store: Annotated[AudioStore, Depends(get_audio_store)],
    secret: Annotated[str, Depends(get_audio_url_secret)],
) -> Signer:
    # Relative URL: the browser reaches FastAPI through the Next proxy (§12), so the
    # request's Host is the internal upstream, not the public origin. The web layer
    # resolves the path. A public base URL env var would be a new contract item.
    def sign(key: str) -> SignedAudio:
        url, expires_at = make_signed_url(
            key,
            ttl=int(AUDIO_URL_TTL.total_seconds()),
            store=store,
            secret=secret,
        )
        return SignedAudio(url=url, expires_at=expires_at)

    return sign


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
