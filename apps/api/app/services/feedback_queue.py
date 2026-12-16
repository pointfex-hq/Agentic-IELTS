"""Post-commit feedback hook. L-29 supplies the worker adapter."""

from typing import Literal, Protocol
from uuid import UUID

FeedbackLang = Literal["en", "bn"]  # feedback languages (§11)


class FeedbackQueue(Protocol):
    def enqueue(self, attempt_id: UUID, lang: FeedbackLang) -> None: ...


class NoopFeedbackQueue:
    def enqueue(self, attempt_id: UUID, lang: FeedbackLang) -> None:
        pass
