from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID, uuid4

import jwt
import psycopg
import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from app.deps import Cursor, get_db, require_admin, require_attempt_owner
from app.main import create_app
from app.routers.auth import REFRESH_COOKIE, REFRESH_PATH
from app.schemas.http import AttemptState, Token, User
from app.services.auth import TokenKind

from .conftest import HttpResponse, SeededTest

AUTH = "/api/v1/auth"
TEST_SECRET = "disposable-test-signing-secret-0123456789"
TEST_ADMIN_KEY = "disposable-test-admin-key"
PASSWORD = "disposable account password"
ADMIN_CHECK = "/_test/admin"


@pytest.fixture
def auth_client(
    conn: psycopg.Connection[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setenv("JWT_SECRET", TEST_SECRET)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    app = create_app()

    def test_db() -> Iterator[Cursor]:
        with conn.transaction(), conn.cursor() as cursor:
            yield cursor

    app.dependency_overrides[get_db] = test_db

    @app.get(ADMIN_CHECK, status_code=204, include_in_schema=False)
    def check_admin(_authorized: Annotated[None, Depends(require_admin)]) -> None:
        pass

    @app.get("/_test/owned/{attempt_id}", status_code=204, include_in_schema=False)
    def check_owner(_attempt: Annotated[dict[str, Any], Depends(require_attempt_owner)]) -> None:
        pass

    with TestClient(app, base_url="https://testserver") as client:
        yield client


def _register(client: TestClient) -> User:
    response = client.post(
        f"{AUTH}/register",
        json={
            "email": f"{uuid4()}@example.test",
            "display_name": "Test learner",
            "password": PASSWORD,
            "role": "admin",
        },
    )
    assert response.status_code == 200
    assert set(response.json()) == {"id", "email", "display_name", "role"}
    user = User.model_validate(response.json())
    assert user.role == "learner"
    return user


def _login(client: TestClient, email: str) -> HttpResponse:
    response: HttpResponse = client.post(
        f"{AUTH}/login", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 200
    assert set(response.json()) == {"access_token"}
    return response


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _expired_token(user_id: UUID, kind: TokenKind) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": str(user_id),
            "iat": now - timedelta(days=8),
            "exp": now - timedelta(seconds=1),
            "token_type": kind,
        },
        TEST_SECRET,
        algorithm="HS256",
    )


def _assert_error(response: HttpResponse, status: int, code: str) -> None:
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


def test_register_login_and_refresh(
    auth_client: TestClient, db: Cursor, caplog: pytest.LogCaptureFixture
) -> None:
    user = _register(auth_client)
    db.execute("SELECT password_hash FROM users WHERE id = %s", (user.id,))
    row = db.fetchone()
    assert row is not None
    password_hash = row["password_hash"]
    assert password_hash.startswith("$argon2id$")
    login = _login(auth_client, user.email.upper())
    access = Token.model_validate(login.json()).access_token
    refresh_cookie = auth_client.cookies.get(REFRESH_COOKIE)
    assert refresh_cookie is not None
    cookie_header = login.headers["set-cookie"]
    for attribute in (
        "HttpOnly",
        "Secure",
        f"Path={REFRESH_PATH}",
        "SameSite=lax",
        "Max-Age=604800",
    ):
        assert attribute in cookie_header

    access_claims = jwt.decode(access, TEST_SECRET, algorithms=["HS256"])
    refresh_claims = jwt.decode(refresh_cookie, TEST_SECRET, algorithms=["HS256"])
    assert access_claims["exp"] - access_claims["iat"] == 3600
    assert refresh_claims["exp"] - refresh_claims["iat"] == 604800

    response = auth_client.post(f"{AUTH}/refresh")
    assert response.status_code == 200
    assert "set-cookie" not in response.headers
    refreshed = Token.model_validate(response.json()).access_token
    assert refreshed != access
    me = auth_client.get(f"{AUTH}/me", headers=_bearer(refreshed))
    assert me.status_code == 200
    assert me.json() == user.model_dump(mode="json")
    assert password_hash not in caplog.text
    assert PASSWORD not in caplog.text


def test_duplicate_registration_conflicts(auth_client: TestClient) -> None:
    user = _register(auth_client)
    response = auth_client.post(
        f"{AUTH}/register",
        json={"email": user.email.upper(), "password": PASSWORD, "display_name": "Duplicate"},
    )
    _assert_error(response, 409, "invalid_request")


@pytest.mark.parametrize("unknown_user", [False, True])
def test_login_rejects_bad_credentials(auth_client: TestClient, unknown_user: bool) -> None:
    user = _register(auth_client)
    email = f"{uuid4()}@example.test" if unknown_user else user.email
    response = auth_client.post(
        f"{AUTH}/login", json={"email": email, "password": "wrong password"}
    )
    _assert_error(response, 401, "not_authenticated")
    assert "set-cookie" not in response.headers


def test_me_rejects_missing_expired_and_invalid_tokens(auth_client: TestClient) -> None:
    _assert_error(auth_client.get(f"{AUTH}/me"), 401, "not_authenticated")
    user = _register(auth_client)
    access = Token.model_validate(_login(auth_client, user.email).json()).access_token
    signed, signature = access.rsplit(".", 1)
    replacement = "B" if signature.startswith("A") else "A"
    modified = f"{signed}.{replacement}{signature[1:]}"
    for token in (modified, _expired_token(user.id, "access"), "not-a-token"):
        response = auth_client.get(f"{AUTH}/me", headers=_bearer(token))
        _assert_error(response, 401, "not_authenticated")

    refresh_cookie = auth_client.cookies.get(REFRESH_COOKIE)
    assert refresh_cookie is not None
    _assert_error(
        auth_client.get(f"{AUTH}/me", headers=_bearer(refresh_cookie)), 401, "not_authenticated"
    )


def test_refresh_rejects_missing_expired_and_invalid_cookies(auth_client: TestClient) -> None:
    _assert_error(auth_client.post(f"{AUTH}/refresh"), 401, "not_authenticated")
    user = _register(auth_client)
    access = Token.model_validate(_login(auth_client, user.email).json()).access_token
    for cookie in (access, _expired_token(user.id, "refresh"), "not-a-cookie"):
        response = auth_client.post(
            f"{AUTH}/refresh", headers={"Cookie": f"{REFRESH_COOKIE}={cookie}"}
        )
        _assert_error(response, 401, "not_authenticated")


def test_admin_dependency_accepts_role_or_key(auth_client: TestClient, db: Cursor) -> None:
    user = _register(auth_client)
    token = Token.model_validate(_login(auth_client, user.email).json()).access_token
    _assert_error(auth_client.get(ADMIN_CHECK), 403, "forbidden")
    _assert_error(auth_client.get(ADMIN_CHECK, headers={"X-Admin-Key": "wrong"}), 403, "forbidden")
    _assert_error(auth_client.get(ADMIN_CHECK, headers=_bearer(token)), 403, "forbidden")
    assert auth_client.get(ADMIN_CHECK, headers={"X-Admin-Key": TEST_ADMIN_KEY}).status_code == 204
    db.execute("UPDATE users SET role = 'admin' WHERE id = %s", (user.id,))
    assert auth_client.get(ADMIN_CHECK, headers=_bearer(token)).status_code == 204


def test_attempt_ownership_with_signed_in_users(
    auth_client: TestClient, make_test: Callable[..., SeededTest]
) -> None:
    published = make_test(sections=1)
    owner = _register(auth_client)
    other_user = _register(auth_client)
    owner_token = Token.model_validate(_login(auth_client, owner.email).json()).access_token
    other_token = Token.model_validate(_login(auth_client, other_user.email).json()).access_token
    response = auth_client.post(
        "/api/v1/attempts",
        json={"test_id": str(published.id), "mode": "practice"},
        headers=_bearer(owner_token),
    )
    assert response.status_code == 200
    attempt = AttemptState.model_validate(response.json())
    for route, success in (("/api/v1/attempts", 200), ("/_test/owned", 204)):
        path = f"{route}/{attempt.id}"
        assert auth_client.get(path, headers=_bearer(owner_token)).status_code == success
        _assert_error(auth_client.get(path, headers=_bearer(other_token)), 403, "forbidden")
        missing = auth_client.get(f"{route}/{uuid4()}", headers=_bearer(other_token))
        _assert_error(missing, 404, "attempt_not_found")
