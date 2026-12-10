from typing import Annotated

from fastapi import APIRouter, Cookie, Request, Response

from app.deps import Auth, CurrentUser, Db
from app.errors import ApiError, ErrorCode
from app.schemas.http import Credentials, Registration, Token, User
from app.services.auth import REFRESH_LIFETIME

router = APIRouter(tags=["auth"])

REFRESH_COOKIE = "refresh_token"
REFRESH_PATH = "/api/v1/auth/refresh"


@router.post("/auth/register", response_model=User)
def register(payload: Registration, db: Db, auth: Auth) -> User:
    return auth.register(db, payload)


@router.post("/auth/login", response_model=Token)
def login(payload: Credentials, request: Request, response: Response, db: Db, auth: Auth) -> Token:
    user = auth.authenticate(db, payload)
    response.set_cookie(
        REFRESH_COOKIE,
        auth.issue_token(user.id, kind="refresh"),
        max_age=int(REFRESH_LIFETIME.total_seconds()),
        path=REFRESH_PATH,
        secure=request.url.scheme == "https",
        httponly=True,
        samesite="lax",
    )
    return Token(access_token=auth.issue_token(user.id, kind="access"))


@router.post("/auth/refresh", response_model=Token)
def refresh(
    db: Db,
    auth: Auth,
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE)] = None,
) -> Token:
    """Exchange the httpOnly refresh cookie set by login for a new access token."""
    if not refresh_token:
        raise ApiError(401, ErrorCode.NOT_AUTHENTICATED)
    user = auth.user_for_token(db, refresh_token, kind="refresh")
    return Token(access_token=auth.issue_token(user.id, kind="access"))


@router.get("/auth/me", response_model=User)
def me(user: CurrentUser) -> User:
    return user
