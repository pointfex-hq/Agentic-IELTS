from fastapi import APIRouter

from app.errors import UnimplementedRouteError
from app.schemas.http import Credentials, Registration, Token, User

router = APIRouter(tags=["auth"])


@router.post("/auth/register", response_model=User)
def register(payload: Registration) -> User:
    raise UnimplementedRouteError


@router.post("/auth/login", response_model=Token)
def login(payload: Credentials) -> Token:
    raise UnimplementedRouteError


@router.get("/auth/me", response_model=User)
def me() -> User:
    raise UnimplementedRouteError
