"""Audio object storage (MASTER_CONTEXT §13).

Object keys are ``audio/{audio_id}.mp3``. Development uses :class:`LocalAudioStore`;
production uses an S3-compatible bucket through :class:`S3AudioStore`. The bucket is
private and audio is served only through short-lived signed URLs.

The local directory defaults to ``var/audio`` at the repository root so the API and the
content pipeline see the same files during development. Tests pass an explicit root.
"""

from __future__ import annotations

import importlib
import os
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any, BinaryIO, Protocol
from uuid import UUID, uuid4

DEFAULT_AUDIO_STORE = "local"
DEFAULT_LOCAL_ROOT = Path(__file__).resolve().parents[3] / "var" / "audio"


def audio_key(audio_id: UUID | str) -> str:
    """Return the canonical storage key for an audio row."""
    return f"audio/{audio_id}.mp3"


def validate_key(key: str) -> str:
    """Reject keys that could escape the store root or name another resource."""
    parts = key.split("/")
    if (
        not key
        or key.startswith("/")
        or "\\" in key
        or ":" in key
        or any(part in ("", ".", "..") for part in parts)
    ):
        raise ValueError(f"invalid audio storage key: {key!r}")
    return key


class AudioStore(Protocol):
    """Storage operations shared by the local and S3 implementations."""

    def put(self, key: str, data: bytes | Path, content_type: str = "audio/mpeg") -> None: ...

    def open(self, key: str) -> BinaryIO: ...

    def exists(self, key: str) -> bool: ...

    def delete(self, key: str) -> None: ...


class LocalAudioStore:
    """Local filesystem store used in development and tests."""

    def __init__(self, root: str | Path = DEFAULT_LOCAL_ROOT) -> None:
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        validate_key(key)
        path = (self.root / key).resolve()
        if path == self.root or self.root not in path.parents:
            raise ValueError(f"audio storage key escapes the root: {key!r}")
        return path

    def put(self, key: str, data: bytes | Path, content_type: str = "audio/mpeg") -> None:
        # The extension already determines the type; no sidecar file is needed.
        del content_type
        destination = self._path(key)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(f"{destination.name}.{uuid4().hex}.tmp")
        if isinstance(data, Path):
            shutil.copyfile(data, temporary)
        else:
            temporary.write_bytes(data)
        os.replace(temporary, destination)

    def open(self, key: str) -> BinaryIO:
        return self._path(key).open("rb")

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


class S3AudioStore:
    """S3-compatible store; the bucket must not have a public policy."""

    def __init__(
        self,
        bucket: str,
        *,
        endpoint_url: str | None = None,
        access_key: str | None = None,
        secret_key: str | None = None,
        region: str | None = None,
        client: Any | None = None,
    ) -> None:
        if not bucket.strip():
            raise ValueError("S3_BUCKET is required when AUDIO_STORE=s3")
        self.bucket = bucket
        self._client: Any = (
            client
            if client is not None
            else self._make_client(endpoint_url, access_key, secret_key, region)
        )

    @staticmethod
    def _make_client(
        endpoint_url: str | None,
        access_key: str | None,
        secret_key: str | None,
        region: str | None,
    ) -> Any:
        try:
            boto3 = importlib.import_module("boto3")
        except ImportError as exc:  # pragma: no cover - depends on the installation
            raise RuntimeError("boto3 is required when AUDIO_STORE=s3") from exc
        return boto3.client(
            "s3",
            endpoint_url=endpoint_url or None,
            aws_access_key_id=access_key or None,
            aws_secret_access_key=secret_key or None,
            region_name=region or None,
        )

    def put(self, key: str, data: bytes | Path, content_type: str = "audio/mpeg") -> None:
        validate_key(key)
        if isinstance(data, Path):
            with data.open("rb") as handle:
                self._client.put_object(
                    Bucket=self.bucket, Key=key, Body=handle, ContentType=content_type
                )
        else:
            self._client.put_object(
                Bucket=self.bucket, Key=key, Body=data, ContentType=content_type
            )

    def open(self, key: str) -> BinaryIO:
        validate_key(key)
        body: BinaryIO = self._client.get_object(Bucket=self.bucket, Key=key)["Body"]
        return body

    def exists(self, key: str) -> bool:
        validate_key(key)
        try:
            self._client.head_object(Bucket=self.bucket, Key=key)
        except Exception as exc:
            if _is_not_found(exc):
                return False
            raise
        return True

    def delete(self, key: str) -> None:
        validate_key(key)
        self._client.delete_object(Bucket=self.bucket, Key=key)

    def presign(self, key: str, ttl_s: int) -> str:
        """Return a presigned GET URL for ``ttl_s`` seconds."""
        validate_key(key)
        url = self._client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=ttl_s,
        )
        return str(url)


def _is_not_found(exc: Exception) -> bool:
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return False
    error = response.get("Error")
    code = error.get("Code") if isinstance(error, dict) else None
    return code in {"404", "NoSuchKey", "NotFound"}


def audio_store_from_env(env: Mapping[str, str] | None = None) -> AudioStore:
    """Build the store selected by ``AUDIO_STORE`` (``local`` by default)."""
    values = os.environ if env is None else env
    kind = values.get("AUDIO_STORE", DEFAULT_AUDIO_STORE).strip().lower() or DEFAULT_AUDIO_STORE
    if kind == "local":
        return LocalAudioStore()
    if kind == "s3":
        return S3AudioStore(
            bucket=values.get("S3_BUCKET", "").strip(),
            endpoint_url=values.get("S3_ENDPOINT", "").strip() or None,
            access_key=values.get("S3_ACCESS_KEY", "").strip() or None,
            secret_key=values.get("S3_SECRET_KEY", "").strip() or None,
        )
    raise ValueError(f"unsupported AUDIO_STORE: {kind!r}")
