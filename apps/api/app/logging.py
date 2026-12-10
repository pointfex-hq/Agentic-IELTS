"""Emit request metadata without URL paths, headers, bodies or exception text."""

import json
import logging
from collections.abc import Awaitable, Callable
from time import monotonic
from uuid import uuid4

from starlette.requests import Request
from starlette.responses import Response

log = logging.getLogger("uvicorn.error")


async def request_log(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    request_id = uuid4().hex
    start = monotonic()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        log.info(
            json.dumps(
                {
                    "request_id": request_id,
                    "status": status,
                    "elapsed_ms": round((monotonic() - start) * 1000),
                }
            )
        )
