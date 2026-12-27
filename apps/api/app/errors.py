"""Stable HTTP errors for the listening service (MASTER_CONTEXT §7)."""

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID


class ErrorCode(StrEnum):
    NOT_IMPLEMENTED = "not_implemented"
    INVALID_REQUEST = "invalid_request"
    NOT_FOUND = "not_found"
    NOT_AUTHENTICATED = "not_authenticated"
    FORBIDDEN = "forbidden"
    RATE_LIMITED = "rate_limited"
    TEST_NOT_FOUND = "test_not_found"
    INVALID_SECTIONS = "invalid_sections"
    SECTION_NOT_STARTED = "section_not_started"
    AUDIO_ALREADY_PLAYED = "audio_already_played"
    ATTEMPT_NOT_FOUND = "attempt_not_found"
    ATTEMPT_ALREADY_SUBMITTED = "attempt_already_submitted"
    ATTEMPT_NOT_SUBMITTED = "attempt_not_submitted"
    INVALID_ANSWER_PAYLOAD = "invalid_answer_payload"
    ANSWER_NOT_EDITABLE = "answer_not_editable"


MESSAGES: dict[ErrorCode, str] = {
    ErrorCode.NOT_IMPLEMENTED: "This operation is not implemented yet.",
    ErrorCode.INVALID_REQUEST: "Invalid request parameters.",
    ErrorCode.NOT_FOUND: "Not found.",
    ErrorCode.NOT_AUTHENTICATED: "Sign in to continue.",
    ErrorCode.FORBIDDEN: "You do not have access to this resource.",
    ErrorCode.RATE_LIMITED: "Too many requests. Try again later.",
    ErrorCode.TEST_NOT_FOUND: "Test not found.",
    ErrorCode.INVALID_SECTIONS: "The selected sections are not valid for this mode.",
    ErrorCode.SECTION_NOT_STARTED: "This section has not been started.",
    ErrorCode.AUDIO_ALREADY_PLAYED: "The audio for this section can no longer be played.",
    ErrorCode.ATTEMPT_NOT_FOUND: "Attempt not found.",
    ErrorCode.ATTEMPT_ALREADY_SUBMITTED: "This attempt has already been submitted.",
    ErrorCode.ATTEMPT_NOT_SUBMITTED: "Submit the attempt to see its result.",
    ErrorCode.INVALID_ANSWER_PAYLOAD: "The answer payload is not valid for this question.",
    ErrorCode.ANSWER_NOT_EDITABLE: "This answer can no longer be changed.",
}

STATUS_CODES: dict[int, ErrorCode] = {
    401: ErrorCode.NOT_AUTHENTICATED,
    403: ErrorCode.FORBIDDEN,
    404: ErrorCode.NOT_FOUND,
    422: ErrorCode.INVALID_REQUEST,
    429: ErrorCode.RATE_LIMITED,
    501: ErrorCode.NOT_IMPLEMENTED,
}


@dataclass(frozen=True)
class ItemFailure:
    """One failed item of a batch request."""

    question_id: UUID
    code: ErrorCode


class ApiError(Exception):
    """Raised by services and routers; rendered as the §7 error envelope."""

    def __init__(
        self,
        status: int,
        code: ErrorCode,
        items: list[ItemFailure] | None = None,
        *,
        message: str | None = None,
    ) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.items = items
        self.message = message


class UnimplementedRouteError(Exception):
    """The route contract is available before its service implementation."""
