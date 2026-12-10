"""Signed delivery of locally stored audio (MASTER_CONTEXT §7, §13).

Only the local store exposes this endpoint. S3 audio is delivered directly from the
bucket through a presigned URL. Responses are private, never cached, and support a
single HTTP Range request (206) so the player can seek without downloading the file.
"""

from __future__ import annotations

import mimetypes
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated, BinaryIO

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response, StreamingResponse

from app.errors import ApiError, ErrorCode
from app.services.audio_urls import validate_signed_url
from listening_core.audio_store import AudioStore, audio_store_from_env, validate_key

router = APIRouter(tags=["audio"])

_CHUNK_SIZE = 64 * 1024
_RANGE_NOT_SATISFIABLE = 416


def get_audio_store() -> AudioStore:
    return audio_store_from_env()


def get_audio_url_secret() -> str:
    secret = os.environ.get("AUDIO_URL_SECRET", "").strip()
    if not secret:
        raise RuntimeError("AUDIO_URL_SECRET is not configured")
    return secret


def utc_now() -> datetime:
    return datetime.now(UTC)


class RangeError(ValueError):
    """The Range header is malformed or cannot be satisfied."""


def _file_size(handle: BinaryIO) -> int:
    handle.seek(0, os.SEEK_END)
    size = handle.tell()
    handle.seek(0)
    return size


def _parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """Return an inclusive ``(start, end)`` for a single byte range."""
    if header is None:
        return None
    unit, separator, spec = header.partition("=")
    if separator != "=" or unit.strip().lower() != "bytes" or "," in spec:
        raise RangeError(header)
    first, dash, last = spec.strip().partition("-")
    if dash != "-" or not (first or last):
        raise RangeError(header)
    if size == 0:
        raise RangeError(header)
    try:
        if not first:
            suffix = int(last)
            if suffix <= 0:
                raise RangeError(header)
            return max(size - suffix, 0), size - 1
        start = int(first)
        end = int(last) if last else size - 1
    except ValueError as exc:
        raise RangeError(header) from exc
    if start < 0 or start >= size or end < start:
        raise RangeError(header)
    return start, min(end, size - 1)


def _iter_file(handle: BinaryIO, start: int, length: int) -> Iterator[bytes]:
    try:
        handle.seek(start)
        remaining = length
        while remaining > 0:
            chunk = handle.read(min(_CHUNK_SIZE, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk
    finally:
        handle.close()


@router.get("/audio/files/{key:path}")
def stream_audio(
    key: str,
    request: Request,
    store: Annotated[AudioStore, Depends(get_audio_store)],
    secret: Annotated[str, Depends(get_audio_url_secret)],
    now: Annotated[datetime, Depends(utc_now)],
    expires: int | None = None,
    sig: str | None = None,
) -> Response:
    try:
        validate_key(key)
        valid = (
            expires is not None
            and sig is not None
            and validate_signed_url(key, expires, sig, secret=secret, now=now)
        )
    except ValueError:
        valid = False
    if not valid:
        raise ApiError(403, ErrorCode.FORBIDDEN)
    if not store.exists(key):
        raise ApiError(404, ErrorCode.NOT_FOUND)

    handle = store.open(key)
    try:
        size = _file_size(handle)
    except Exception:
        handle.close()
        raise
    try:
        requested = _parse_range(request.headers.get("range"), size)
    except RangeError:
        handle.close()
        return Response(
            status_code=_RANGE_NOT_SATISFIABLE,
            headers={
                "Accept-Ranges": "bytes",
                "Cache-Control": "private, no-store",
                "Content-Range": f"bytes */{size}",
            },
        )

    if requested is None:
        start, end = 0, size - 1
        status = 200
    else:
        start, end = requested
        status = 206
    length = max(end - start + 1, 0)
    headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "private, no-store",
        "Content-Length": str(length),
    }
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    media_type = mimetypes.guess_type(key)[0] or "audio/mpeg"
    return StreamingResponse(
        _iter_file(handle, start, length),
        status_code=status,
        headers=headers,
        media_type=media_type,
    )
