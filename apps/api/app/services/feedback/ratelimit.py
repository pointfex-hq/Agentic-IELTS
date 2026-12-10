"""Single-worker feedback regeneration limiter."""

from collections import deque
from threading import Lock
from time import monotonic
from uuid import UUID

from fastapi import HTTPException


class FeedbackLimiter:
    def __init__(self, limit: int = 5, seconds: int = 3600) -> None:
        self.limit = limit
        self.seconds = seconds
        self.by_user: dict[UUID, deque[float]] = {}
        self.lock = Lock()

    def check(self, user: UUID) -> None:
        with self.lock:
            now = monotonic()
            hits = self.by_user.setdefault(user, deque())
            while hits and hits[0] <= now - self.seconds:
                hits.popleft()
            if len(hits) >= self.limit:
                raise HTTPException(
                    429, detail={"code": "rate_limited", "message": "Try again later."}
                )
            hits.append(now)
