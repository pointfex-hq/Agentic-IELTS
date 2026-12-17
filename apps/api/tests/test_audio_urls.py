"""Audio storage, signed URLs and the local streaming endpoint (L-10)."""

import io
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.deps import Cursor
from app.main import create_app
from app.routers.audio import audio_signer
from app.routers.audio_files import get_audio_store, get_audio_url_secret, utc_now
from app.services.audio_urls import make_signed_url, signature, validate_signed_url
from listening_core.audio_store import (
    LocalAudioStore,
    S3AudioStore,
    audio_key,
    audio_store_from_env,
    validate_key,
)

from .conftest import Clock

SECRET = "test-audio-secret"
START = datetime(2026, 1, 15, 9, 0, tzinfo=UTC)
MP3 = b"ID3" + bytes(range(256)) * 4


class AudioSetup(NamedTuple):
    client: TestClient
    store: LocalAudioStore
    clock: Clock
    secret: str


@pytest.fixture
def audio_setup(tmp_path: Path) -> Iterator[AudioSetup]:
    store = LocalAudioStore(tmp_path)
    clock = Clock(START)
    service = create_app()
    service.dependency_overrides[get_audio_store] = lambda: store
    service.dependency_overrides[get_audio_url_secret] = lambda: SECRET
    service.dependency_overrides[utc_now] = lambda: clock.now
    with TestClient(service) as client:
        yield AudioSetup(client, store, clock, SECRET)


def signed_url(setup: AudioSetup, key: str, *, ttl: int = 900, now: datetime | None = None) -> str:
    url, _ = make_signed_url(
        key,
        ttl=ttl,
        store=setup.store,
        secret=setup.secret,
        now=now or setup.clock.now,
    )
    return url


# ------------------------------------------------------------------ storage basics


def test_audio_key_is_canonical() -> None:
    audio_id = uuid4()
    assert audio_key(audio_id) == f"audio/{audio_id}.mp3"
    assert audio_key(str(audio_id)) == f"audio/{audio_id}.mp3"


@pytest.mark.parametrize(
    "key",
    ["", "/audio/x.mp3", "audio/../x.mp3", "audio//x.mp3", "audio\\x.mp3", "C:/x.mp3", "audio/"],
)
def test_validate_key_rejects_unsafe_keys(key: str) -> None:
    with pytest.raises(ValueError):
        validate_key(key)


def test_local_store_round_trip(tmp_path: Path) -> None:
    store = LocalAudioStore(tmp_path)
    key = audio_key(uuid4())
    assert not store.exists(key)
    store.put(key, MP3, "audio/mpeg")
    assert store.exists(key)
    with store.open(key) as handle:
        assert handle.read() == MP3
    store.delete(key)
    assert not store.exists(key)
    store.delete(key)  # idempotent


def test_local_store_put_from_path(tmp_path: Path) -> None:
    source = tmp_path / "source.mp3"
    source.write_bytes(MP3)
    store = LocalAudioStore(tmp_path / "objects")
    key = audio_key(uuid4())
    store.put(key, source, "audio/mpeg")
    with store.open(key) as handle:
        assert handle.read() == MP3


def test_local_store_rejects_escaping_key(tmp_path: Path) -> None:
    store = LocalAudioStore(tmp_path / "objects")
    with pytest.raises(ValueError):
        store.put("../outside.mp3", b"x")
    with pytest.raises(ValueError):
        store.open("/etc/passwd")


def test_audio_store_from_env_selects_local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUDIO_STORE", "LOCAL")
    assert isinstance(audio_store_from_env(), LocalAudioStore)


def test_audio_store_from_env_rejects_unknown() -> None:
    with pytest.raises(ValueError):
        audio_store_from_env({"AUDIO_STORE": "gcs"})


# ------------------------------------------------------------------ signed URLs


def test_signed_url_uses_configured_base_url() -> None:
    url, _ = make_signed_url(
        audio_key(uuid4()),
        store=LocalAudioStore(),
        secret=SECRET,
        base_url="https://api.example/",
    )
    assert url.startswith("https://api.example/api/v1/audio/files/audio/")
    assert "expires=" in url and "sig=" in url


def test_make_signed_url_requires_positive_ttl() -> None:
    with pytest.raises(ValueError):
        make_signed_url(audio_key(uuid4()), ttl=0, store=LocalAudioStore(), secret=SECRET)


def test_signature_binds_key_and_expiry() -> None:
    key = audio_key(uuid4())
    expires = int(START.timestamp()) + 900
    digest = signature(SECRET, key, expires)
    assert validate_signed_url(key, expires, digest, secret=SECRET, now=START)
    assert not validate_signed_url(key, expires + 1, digest, secret=SECRET, now=START)
    assert not validate_signed_url(audio_key(uuid4()), expires, digest, secret=SECRET, now=START)


# ------------------------------------------------------------------ streaming endpoint


def test_valid_signed_url_streams_audio(audio_setup: AudioSetup) -> None:
    key = audio_key(uuid4())
    audio_setup.store.put(key, MP3, "audio/mpeg")
    response = audio_setup.client.get(signed_url(audio_setup, key))
    assert response.status_code == 200
    assert response.content == MP3
    assert response.headers["content-type"] == "audio/mpeg"
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["accept-ranges"] == "bytes"
    assert response.headers["content-length"] == str(len(MP3))


def test_expired_signed_url_is_forbidden(audio_setup: AudioSetup) -> None:
    key = audio_key(uuid4())
    audio_setup.store.put(key, MP3, "audio/mpeg")
    url = signed_url(audio_setup, key, ttl=60)
    audio_setup.clock.advance(60)
    response = audio_setup.client.get(url)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_tampered_signature_is_forbidden(audio_setup: AudioSetup) -> None:
    key = audio_key(uuid4())
    audio_setup.store.put(key, MP3, "audio/mpeg")
    url = signed_url(audio_setup, key)
    tampered = url[:-1] + ("0" if url[-1] != "0" else "1")
    response = audio_setup.client.get(tampered)
    assert response.status_code == 403


def test_tampered_key_is_forbidden(audio_setup: AudioSetup) -> None:
    key = audio_key(uuid4())
    other = audio_key(uuid4())
    audio_setup.store.put(key, MP3, "audio/mpeg")
    response = audio_setup.client.get(signed_url(audio_setup, key).replace(key, other))
    assert response.status_code == 403


def test_non_ascii_signature_is_forbidden(audio_setup: AudioSetup) -> None:
    key = audio_key(uuid4())
    audio_setup.store.put(key, MP3, "audio/mpeg")
    expires = int(audio_setup.clock.now.timestamp()) + 900
    response = audio_setup.client.get(f"/api/v1/audio/files/{key}?expires={expires}&sig=%C3%A9")
    assert response.status_code == 403


def test_missing_file_returns_404(audio_setup: AudioSetup) -> None:
    response = audio_setup.client.get(signed_url(audio_setup, audio_key(uuid4())))
    assert response.status_code == 404


@pytest.mark.parametrize(
    ("header", "expected", "expected_range"),
    [
        ("bytes=10-19", MP3[10:20], f"bytes 10-19/{len(MP3)}"),
        ("bytes=100-", MP3[100:], f"bytes 100-{len(MP3) - 1}/{len(MP3)}"),
        ("bytes=-10", MP3[-10:], f"bytes {len(MP3) - 10}-{len(MP3) - 1}/{len(MP3)}"),
    ],
)
def test_range_request_returns_requested_bytes(
    audio_setup: AudioSetup, header: str, expected: bytes, expected_range: str
) -> None:
    key = audio_key(uuid4())
    audio_setup.store.put(key, MP3, "audio/mpeg")
    response = audio_setup.client.get(signed_url(audio_setup, key), headers={"Range": header})
    assert response.status_code == 206
    assert response.content == expected
    assert response.headers["content-range"] == expected_range
    assert response.headers["content-length"] == str(len(expected))
    assert response.headers["cache-control"] == "private, no-store"


@pytest.mark.parametrize("header", ["bytes=999999-", "bytes=5-1", "items=0-1", "bytes=0-1,3-4"])
def test_unsatisfiable_range_returns_416(audio_setup: AudioSetup, header: str) -> None:
    key = audio_key(uuid4())
    audio_setup.store.put(key, MP3, "audio/mpeg")
    response = audio_setup.client.get(signed_url(audio_setup, key), headers={"Range": header})
    assert response.status_code == 416
    assert response.headers["content-range"] == f"bytes */{len(MP3)}"


def test_unsigned_direct_path_is_forbidden(audio_setup: AudioSetup) -> None:
    key = audio_key(uuid4())
    audio_setup.store.put(key, MP3, "audio/mpeg")
    response = audio_setup.client.get(f"/api/v1/audio/files/{key}")
    assert response.status_code == 403


def test_signer_returns_relative_url(audio_setup: AudioSetup) -> None:
    key = audio_key(uuid4())
    audio_setup.store.put(key, MP3, "audio/mpeg")
    signer = audio_signer(audio_setup.store, audio_setup.secret)
    signed = signer(key)
    assert signed.url.startswith("/api/v1/audio/files/")
    assert "://" not in signed.url
    response = audio_setup.client.get(signed.url)
    assert response.status_code == 200
    assert response.content == MP3


# ------------------------------------------------------------------ S3 adapter


class FakeNotFoundError(Exception):
    def __init__(self) -> None:
        super().__init__("not found")
        self.response = {"Error": {"Code": "404"}}


class FakeS3Client:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.calls: list[tuple[str, Any]] = []

    def put_object(self, **kwargs: Any) -> None:
        self.objects[(kwargs["Bucket"], kwargs["Key"])] = kwargs["Body"]
        self.calls.append(("put_object", kwargs))

    def get_object(self, **kwargs: Any) -> dict[str, Any]:
        bucket = kwargs["Bucket"]
        key = kwargs["Key"]
        return {"Body": io.BytesIO(self.objects[(bucket, key)])}

    def head_object(self, **kwargs: Any) -> dict[str, Any]:
        if (kwargs["Bucket"], kwargs["Key"]) not in self.objects:
            raise FakeNotFoundError
        return {}

    def delete_object(self, **kwargs: Any) -> None:
        self.objects.pop((kwargs["Bucket"], kwargs["Key"]), None)
        self.calls.append(("delete_object", kwargs))

    def generate_presigned_url(self, operation: str, **kwargs: Any) -> str:
        params: dict[str, str] = kwargs["Params"]
        expires_in: int = kwargs["ExpiresIn"]
        self.calls.append(("presign", {"operation": operation, **params, "ExpiresIn": expires_in}))
        return f"https://s3.test/{params['Bucket']}/{params['Key']}?expires={expires_in}"


def test_s3_store_round_trip_uses_client() -> None:
    client = FakeS3Client()
    store = S3AudioStore("bucket", client=client)
    key = audio_key(uuid4())
    store.put(key, MP3, "audio/mpeg")
    assert store.exists(key)
    with store.open(key) as handle:
        assert handle.read() == MP3
    store.delete(key)
    assert not store.exists(key)


def test_s3_presign_returns_url_and_expiry() -> None:
    client = FakeS3Client()
    store = S3AudioStore("bucket", client=client)
    key = audio_key(uuid4())
    url, expires_at = make_signed_url(key, ttl=900, store=store, now=START)
    assert url == f"https://s3.test/bucket/{key}?expires=900"
    assert expires_at == START + timedelta(seconds=900)
    assert (
        "presign",
        {"operation": "get_object", "Bucket": "bucket", "Key": key, "ExpiresIn": 900},
    ) in (client.calls)


# ------------------------------------------------------------------ admin upload


def test_admin_upload_creates_row_and_file(
    client: TestClient,
    db: Cursor,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = LocalAudioStore(tmp_path)
    client.app.dependency_overrides[get_audio_store] = lambda: store  # type: ignore[attr-defined]
    client.app.dependency_overrides[get_audio_url_secret] = lambda: SECRET  # type: ignore[attr-defined]
    monkeypatch.setenv("ADMIN_API_KEY", "admin-key")

    response = client.post(
        "/api/v1/admin/audio",
        content=MP3,
        headers={"X-Admin-Key": "admin-key", "Content-Type": "application/octet-stream"},
    )
    assert response.status_code == 200
    body = response.json()
    audio_id = UUID(body["id"])
    assert body == {"id": str(audio_id), "storage_key": f"audio/{audio_id}.mp3"}

    db.execute(
        """SELECT id, storage_key, duration_s, source, speakers, qa_status
        FROM audios WHERE id=%s""",
        (audio_id,),
    )
    row = db.fetchone()
    assert row is not None
    assert row["storage_key"] == body["storage_key"] == audio_key(audio_id)
    assert row["duration_s"] == 0.0
    assert row["source"] == "tts"
    assert row["speakers"] == []
    assert row["qa_status"] == "pending"
    assert store.exists(row["storage_key"])

    url, _ = make_signed_url(row["storage_key"], store=store, secret=SECRET, now=datetime.now(UTC))
    streamed = client.get(url)
    assert streamed.status_code == 200
    assert streamed.content == MP3


@pytest.mark.parametrize("provided", [None, "wrong-key", b"\xe9"])
def test_admin_upload_requires_key(
    client: TestClient,
    db: Cursor,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    provided: str | bytes | None,
) -> None:
    store = LocalAudioStore(tmp_path)
    client.app.dependency_overrides[get_audio_store] = lambda: store  # type: ignore[attr-defined]
    monkeypatch.setenv("ADMIN_API_KEY", "admin-key")
    headers: dict[str, str] | dict[bytes, bytes]
    if isinstance(provided, bytes):
        headers = {
            b"Content-Type": b"application/octet-stream",
            b"X-Admin-Key": provided,
        }
    else:
        string_headers = {"Content-Type": "application/octet-stream"}
        if provided is not None:
            string_headers["X-Admin-Key"] = provided
        headers = string_headers

    response = client.post("/api/v1/admin/audio", content=MP3, headers=headers)
    assert response.status_code == 403
    db.execute("SELECT count(*) AS total FROM audios")
    row = db.fetchone()
    assert row is not None and row["total"] == 0
    assert not any(tmp_path.rglob("*.mp3"))


def test_admin_upload_rejects_empty_body(
    client: TestClient,
    db: Cursor,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = LocalAudioStore(tmp_path)
    client.app.dependency_overrides[get_audio_store] = lambda: store  # type: ignore[attr-defined]
    monkeypatch.setenv("ADMIN_API_KEY", "admin-key")

    response = client.post(
        "/api/v1/admin/audio",
        content=b"",
        headers={"X-Admin-Key": "admin-key", "Content-Type": "application/octet-stream"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    db.execute("SELECT count(*) AS total FROM audios")
    row = db.fetchone()
    assert row is not None and row["total"] == 0
    assert not any(tmp_path.rglob("*.mp3"))
