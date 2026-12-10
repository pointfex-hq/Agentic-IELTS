from typing import Annotated

from fastapi import APIRouter, Cookie

from app.errors import UnimplementedRouteError
from app.schemas.http import Credentials, Registration, Token, User

router = APIRouter(tags=["auth"])

REFRESH_COOKIE = "refresh_token"


@router.post("/auth/register", response_model=User)
def register(payload: Registration) -> User:
    raise UnimplementedRouteError


@router.post("/auth/login", response_model=Token)
def login(payload: Credentials) -> Token:
    raise UnimplementedRouteError


@router.post("/auth/refresh", response_model=Token)
def refresh(
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE)] = None,
) -> Token:
    """Exchange the httpOnly refresh cookie set by login for a new access token."""
    raise UnimplementedRouteError


@router.get("/auth/me", response_model=User)
def me() -> User:
    raise UnimplementedRouteError
