"""Request dependencies: one PostgreSQL transaction per request and the signed-in user."""

import os
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated, Any, Protocol
from uuid import UUID

import psycopg
from fastapi import Depends
from psycopg.rows import dict_row

from app.errors import ApiError, ErrorCode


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


def current_user_id() -> UUID:
    # TODO(L-21): replace with the JWT-backed user from the auth module. Until it is
    # merged every learner route answers 401, so nothing is reachable without auth.
    raise ApiError(401, ErrorCode.NOT_AUTHENTICATED)


Db = Annotated[Cursor, Depends(get_db, scope="function")]
UserId = Annotated[UUID, Depends(current_user_id)]
Now = Annotated[datetime, Depends(server_now)]
