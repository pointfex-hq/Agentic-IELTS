"""Request protections for one API worker."""

import os
from collections import deque
from collections.abc import Awaitable, Callable
from ipaddress import ip_network
from threading import Lock
from time import monotonic

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse, Response
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.deps import UserId
from app.errors import MESSAGES, ApiError, ErrorCode


class Limiter:
    def __init__(self, limit: int, window: int) -> None:
        self.limit = limit
        self.window = window
        self.lock = Lock()
        self.buckets: dict[str, deque[float]] = {}
        self.cleanup = 0.0

    def allow(self, key: str) -> bool:
        with self.lock:
            now = monotonic()
            if now >= self.cleanup:
                self.buckets = {k: v for k, v in self.buckets.items() if v[-1] > now - self.window}
                self.cleanup = now + self.window
            hits = self.buckets.setdefault(key, deque())
            while hits and hits[0] <= now - self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            return True


def limit_submission(request: Request, user: UserId) -> None:
    if request.method != "POST" or not request.url.path.rstrip("/").endswith("/submit"):
        return
    if not request.app.state.submit_limiter.allow(str(user)):
        raise ApiError(429, ErrorCode.RATE_LIMITED)


def configure_security(
    app: FastAPI, origins: list[str], *, limit: int = 10, window: int = 60
) -> None:
    if "*" in origins:
        raise ValueError("credentialed requests require explicit origins")
    auth = Limiter(limit, window)
    app.state.submit_limiter = Limiter(limit, window)

    @app.middleware("http")
    async def protect(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        path = request.url.path.rstrip("/")
        response: Response
        if (
            request.method == "POST"
            and path in {"/api/v1/auth/login", "/api/v1/auth/register"}
            and not auth.allow(f"{request.client.host if request.client else ''}:{path}")
        ):
            response = JSONResponse(
                {
                    "error": {
                        "code": ErrorCode.RATE_LIMITED,
                        "message": MESSAGES[ErrorCode.RATE_LIMITED],
                    }
                },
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

    # Process forwarding metadata before rate limiting and HSTS.
    proxies = [
        str(ip_network(item.strip()))
        for item in os.getenv("TRUSTED_PROXIES", "").split(",")
        if item.strip()
    ]
    if any(ip_network(network).prefixlen == 0 for network in proxies):
        raise ValueError("TRUSTED_PROXIES must identify specific ingress addresses")
    if proxies:
        app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=proxies)
