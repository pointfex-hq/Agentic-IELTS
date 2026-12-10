"""Server-side Listening mode rules. Pass a server clock and lock the attempt before mutation."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, Protocol
from uuid import UUID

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


class PlaybackCursor(Protocol):
    def execute(self, query: str, params: tuple[object, ...]) -> object: ...
    def fetchone(self) -> dict[str, Any] | None: ...


def issue_audio[T](
    db: PlaybackCursor,
    attempt_id: UUID,
    user_id: UUID,
    number: int,
    now: datetime,
    sign: Callable[[str], T],
) -> T:
    """Serialize concurrent playback requests. Commit the transaction before returning the URL."""
    db.execute(
        """SELECT a.user_id,a.status,a.mode,a.current_section,a.section_nos,
        w.started_at,w.deadline_at,w.audio_play_count,au.storage_key FROM attempts a
        JOIN sections s ON s.test_id=a.test_id AND s.section_no=%s
        JOIN audios au ON au.id=s.audio_id LEFT JOIN attempt_sections w
        ON w.attempt_id=a.id AND w.section_no=s.section_no WHERE a.id=%s FOR UPDATE OF a""",
        (number, attempt_id),
    )
    row = db.fetchone()
    if row is None:
        raise ModeError(404, "attempt_not_found")
    if row["user_id"] != user_id:
        raise ModeError(403, "forbidden")
    # Read after acquiring the attempt lock to see the latest competing grant.
    db.execute(
        """SELECT started_at,deadline_at,audio_play_count FROM attempt_sections
        WHERE attempt_id=%s AND section_no=%s FOR UPDATE""",
        (attempt_id, number),
    )
    window = db.fetchone()
    if window is None:
        raise ModeError(409, "section_not_started")
    attempt = AttemptWindow(
        row["mode"],
        row["status"] == "submitted",
        row["current_section"],
        tuple(row["section_nos"]),
        None,
    )
    section = SectionWindow(
        number, window["started_at"], window["deadline_at"], window["audio_play_count"]
    )
    can_issue_audio(attempt, section, now)
    grant = sign(row["storage_key"])
    db.execute(
        """UPDATE attempt_sections SET audio_play_count=audio_play_count+1,
        last_audio_url_issued_at=%s,updated_at=%s WHERE attempt_id=%s AND section_no=%s""",
        (now, now, attempt_id, number),
    )
    return grant
