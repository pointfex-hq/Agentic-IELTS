"""Local accounts and signed tokens for the Listening API."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Literal, Protocol
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.errors import ApiError, ErrorCode
from app.schemas.http import Credentials, Registration, User

if TYPE_CHECKING:
    from app.deps import Cursor

TokenKind = Literal["access", "refresh"]
ACCESS_LIFETIME = timedelta(minutes=60)
REFRESH_LIFETIME = timedelta(days=7)


class AuthProvider(Protocol):
    def register(self, db: Cursor, payload: Registration) -> User: ...
    def authenticate(self, db: Cursor, credentials: Credentials) -> User: ...
    def issue_token(self, user_id: UUID, *, kind: TokenKind) -> str: ...
    def user_for_token(self, db: Cursor, token: str, *, kind: TokenKind) -> User: ...


def _signing_key() -> str:
    key = os.environ.get("JWT_SECRET")
    if not key:
        raise ApiError(401, ErrorCode.NOT_AUTHENTICATED)
    return key


class LocalAuthProvider:
    def __init__(self) -> None:
        self._hasher = PasswordHasher()
        # Perform a password check for unknown emails too.
        self._unknown_account_hash = self._hasher.hash(uuid4().hex)

    def register(self, db: Cursor, payload: Registration) -> User:
        email = payload.email.strip().lower()
        display_name = payload.display_name.strip()
        if not email or not payload.password or not display_name:
            raise ApiError(422, ErrorCode.INVALID_REQUEST)
        password_hash = self._hasher.hash(payload.password)
        db.execute(
            """INSERT INTO users (email, password_hash, display_name, role)
            VALUES (%s, %s, %s, 'learner') ON CONFLICT (email) DO NOTHING
            RETURNING id, email, display_name, role""",
            (email, password_hash, display_name),
        )
        row = db.fetchone()
        if row is None:
            raise ApiError(409, ErrorCode.INVALID_REQUEST)
        return User.model_validate(row)

    def authenticate(self, db: Cursor, credentials: Credentials) -> User:
        db.execute(
            "SELECT id, email, display_name, role, password_hash FROM users WHERE email = %s",
            (credentials.email.strip().lower(),),
        )
        row = db.fetchone()
        password_hash = self._unknown_account_hash if row is None else row.pop("password_hash")
        try:
            self._hasher.verify(password_hash, credentials.password)
        except (InvalidHashError, VerificationError):
            raise ApiError(401, ErrorCode.NOT_AUTHENTICATED) from None
        if row is None:
            raise ApiError(401, ErrorCode.NOT_AUTHENTICATED)
        return User.model_validate(row)

    def issue_token(self, user_id: UUID, *, kind: TokenKind) -> str:
        now = datetime.now(UTC)
        lifetime = ACCESS_LIFETIME if kind == "access" else REFRESH_LIFETIME
        return jwt.encode(
            {
                "sub": str(user_id),
                "iat": now,
                "exp": now + lifetime,
                "jti": str(uuid4()),
                "token_type": kind,
            },
            _signing_key(),
            algorithm="HS256",
        )

    def user_for_token(self, db: Cursor, token: str, *, kind: TokenKind) -> User:
        try:
            claims = jwt.decode(
                token,
                _signing_key(),
                algorithms=["HS256"],
                options={"require": ["sub", "iat", "exp", "token_type"]},
            )
            user_id = UUID(claims["sub"])
        except (jwt.InvalidTokenError, ValueError):
            raise ApiError(401, ErrorCode.NOT_AUTHENTICATED) from None
        if claims["token_type"] != kind:
            raise ApiError(401, ErrorCode.NOT_AUTHENTICATED)
        db.execute("SELECT id, email, display_name, role FROM users WHERE id = %s", (user_id,))
        row = db.fetchone()
        if row is None:
            raise ApiError(401, ErrorCode.NOT_AUTHENTICATED)
        return User.model_validate(row)
