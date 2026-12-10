"""Server-side Listening mode rules. Pass a server clock and lock the attempt before mutation."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

SECTION_GRACE = timedelta(seconds=30)
Mode = Literal["exam", "practice"]


class ModeError(ValueError):
    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class SectionWindow:
    section_no: int
    started_at: datetime | None
    deadline_at: datetime | None
    audio_play_count: int


@dataclass(frozen=True)
class AttemptWindow:
    mode: Mode
    submitted: bool
    current_section: int
    section_nos: tuple[int, ...]
    final_deadline: datetime | None


def section_deadline(start: datetime, duration_s: float) -> datetime:
    if duration_s < 0:
        raise ValueError("negative audio duration")
    return start + timedelta(seconds=duration_s) + SECTION_GRACE


def review_deadline(last_deadline: datetime, review_seconds: int) -> datetime:
    if review_seconds < 0:
        raise ValueError("negative review window")
    return last_deadline + timedelta(seconds=review_seconds)


def check_start(attempt: AttemptWindow, number: int, started: set[int]) -> None:
    if attempt.submitted:
        raise ModeError(409, "attempt_already_submitted")
    if number not in attempt.section_nos:
        raise ModeError(409, "section_not_started")
    if attempt.mode == "exam" and any(n not in started for n in attempt.section_nos if n < number):
        raise ModeError(409, "section_not_started")


def can_issue_audio(attempt: AttemptWindow, section: SectionWindow, now: datetime) -> None:
    if attempt.submitted:
        raise ModeError(409, "attempt_already_submitted")
    if section.section_no not in attempt.section_nos or section.started_at is None:
        raise ModeError(409, "section_not_started")
    if attempt.mode == "exam":
        if section.section_no != attempt.current_section or section.audio_play_count:
            raise ModeError(403, "audio_already_played")
        if section.deadline_at is not None and now >= section.deadline_at:
            raise ModeError(403, "audio_already_played")


def is_editable(attempt: AttemptWindow, question_section: int, now: datetime) -> bool:
    if attempt.submitted or question_section not in attempt.section_nos:
        return False
    if attempt.mode == "practice":
        return True
    return question_section <= attempt.current_section and (
        attempt.final_deadline is None or now < attempt.final_deadline
    )
