"""Request dependencies: one PostgreSQL transaction per request and the signed-in user."""

import os
from collections.abc import Iterator
from datetime import UTC, datetime
from secrets import compare_digest
from typing import Annotated, Any, Protocol
from uuid import UUID

import psycopg
from fastapi import Depends, Header, Request
from psycopg.rows import dict_row

from app.errors import ApiError, ErrorCode
from app.schemas.http import User
from app.services.auth import AuthProvider, LocalAuthProvider


class Cursor(Protocol):
    def execute(self, query: str, params: Any = ()) -> object: ...
    def fetchone(self) -> dict[str, Any] | None: ...
    def fetchall(self) -> list[dict[str, Any]]: ...


def get_db() -> Iterator[Cursor]:
    """Commit when the handler returns, roll back when it raises.

    Used with ``scope="function"`` so the commit happens before the response is sent.
    """
    url = os.environ["DATABASE_URL"]
    with psycopg.connect(url, row_factory=dict_row) as connection, connection.cursor() as cursor:
        yield cursor


def server_now() -> datetime:
    """The only clock used for exam rules; client time is never trusted."""
    return datetime.now(UTC)


_local_auth = LocalAuthProvider()


def get_auth_provider() -> AuthProvider:
    return _local_auth


Db = Annotated[Cursor, Depends(get_db, scope="function")]
Auth = Annotated[AuthProvider, Depends(get_auth_provider)]
Now = Annotated[datetime, Depends(server_now)]


def get_current_user(request: Request, db: Db, auth: Auth) -> User:
    authorization = request.headers.get("Authorization", "").split()
    if len(authorization) != 2 or authorization[0].lower() != "bearer":
        raise ApiError(401, ErrorCode.NOT_AUTHENTICATED)
    return auth.user_for_token(db, authorization[1], kind="access")


CurrentUser = Annotated[User, Depends(get_current_user)]


def current_user_id(user: CurrentUser) -> UUID:
    return user.id


UserId = Annotated[UUID, Depends(current_user_id)]


def require_admin(
    request: Request,
    db: Db,
    auth: Auth,
    x_admin_key: Annotated[str | None, Header(alias="X-Admin-Key")] = None,
) -> None:
    expected = os.environ.get("ADMIN_API_KEY", "").strip()
    if (
        expected
        and x_admin_key is not None
        and compare_digest(x_admin_key.encode("utf-8"), expected.encode("utf-8"))
    ):
        return
    try:
        user = get_current_user(request, db, auth)
    except ApiError as error:
        if error.code != ErrorCode.NOT_AUTHENTICATED:
            raise
        raise ApiError(403, ErrorCode.FORBIDDEN) from None
    if user.role != "admin":
        raise ApiError(403, ErrorCode.FORBIDDEN)


def require_attempt_owner(attempt_id: UUID, db: Db, user_id: UserId) -> dict[str, Any]:
    from app.services.sessions import owned_attempt

    return owned_attempt(db, user_id, attempt_id)
