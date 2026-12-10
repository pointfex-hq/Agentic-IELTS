"""Stable HTTP errors for the listening service."""

from enum import StrEnum


class ErrorCode(StrEnum):
    NOT_IMPLEMENTED = "not_implemented"
    AUDIO_ALREADY_PLAYED = "audio_already_played"
    ATTEMPT_NOT_FOUND = "attempt_not_found"
    ATTEMPT_ALREADY_SUBMITTED = "attempt_already_submitted"
    INVALID_ANSWER_PAYLOAD = "invalid_answer_payload"


class UnimplementedRouteError(Exception):
    """The route contract is available before its service implementation."""
