"""Post-commit feedback hook. L-29 supplies the worker adapter."""

from typing import Protocol
from uuid import UUID


class FeedbackQueue(Protocol):
    def enqueue(self, attempt_id: UUID) -> None: ...


class NoopFeedbackQueue:
    def enqueue(self, attempt_id: UUID) -> None:
        pass
