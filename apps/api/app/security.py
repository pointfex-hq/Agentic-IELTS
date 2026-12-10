"""HTTP protections for the Listening API."""

import re
from collections import deque
from collections.abc import Awaitable, Callable
from threading import Lock
from time import monotonic

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse, Response

LIMITED = re.compile(
    r"^/api/v1/(auth/(login|register)|attempts/[^/]+/(submit|feedback/regenerate))/?$"
)


def configure_security(
    app: FastAPI, origins: list[str], *, limit: int = 10, window: int = 60
) -> None:
    if "*" in origins:
        raise ValueError("credentialed requests require explicit origins")
    buckets: dict[tuple[str, str], deque[float]] = {}
    lock = Lock()
    next_cleanup = 0.0

    @app.middleware("http")
    async def protect(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        nonlocal next_cleanup
        match = LIMITED.fullmatch(request.url.path)
        limited = False
        if request.method == "POST" and match:
            key = (
                request.client.host if request.client else "",
                match[2] or request.url.path.split("/")[-1],
            )
            now = monotonic()
            with lock:
                if now >= next_cleanup:
                    for old in [k for k, v in buckets.items() if v[-1] <= now - window]:
                        del buckets[old]
                    next_cleanup = now + window
                hits = buckets.setdefault(key, deque())
                while hits and hits[0] <= now - window:
                    hits.popleft()
                limited = len(hits) >= limit
                if not limited:
                    hits.append(now)
        response: Response
        if limited:
            response = JSONResponse(
                {"error": {"code": "rate_limited", "message": "Try again later."}},
                status_code=429,
                headers={"Retry-After": str(window)},
            )
        else:
            response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH"],
        allow_headers=["Authorization", "Content-Type", "X-Admin-Key"],
    )
