"""Exam vs practice rules, enforced on the server clock (MASTER_CONTEXT §4, L-23; §R2, R-10).

Product decisions (change them here, nowhere else):
Listening:
- Exam: sections are started in order 1..4. Each section's audio is issued once,
  only while it is the current section and before its deadline.
- Section deadline = section start + audio duration + SECTION_GRACE.
- After the last section's deadline the learner gets EXAM_REVIEW_SECONDS
  (env, default 120 s, like the computer-delivered test) to check answers. Answers
  are locked after that final deadline.
- Practice: any section order, unlimited audio, no deadlines.
- After submit (both modes): answers are locked and the attempt's sections can be replayed
  without limit for review (feedback page). Those plays are not counted.

Reading (§R2, §R6):
- Exam: requires sections [1, 2, 3]. All sections open immediately on attempt start with
  one shared overall deadline = started_at + READING_EXAM_SECONDS (default 3600 s).
  Learners may move freely between passages 1..3. Answers lock at
  deadline_at + READING_GRACE_SECONDS (default 10 s).
- Practice: any 1..3 distinct sections, no deadline.
- Section start endpoint is an idempotent no-op for Reading; audio/transcript return 404.
- After submit (both modes): answers are locked.
"""

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from app.deps import Cursor
from app.errors import ApiError, ErrorCode
from listening_core.config import DEFAULT_READING_GRACE_SECONDS, load_reading_settings

SECTION_GRACE = timedelta(seconds=30)
DEFAULT_EXAM_REVIEW_SECONDS = 120

Mode = Literal["exam", "practice"]
Module = Literal["listening", "reading"]


def review_window(env: Mapping[str, str] | None = None) -> timedelta:
    raw = (os.environ if env is None else env).get("EXAM_REVIEW_SECONDS") or ""
    seconds = int(raw) if raw.strip() else DEFAULT_EXAM_REVIEW_SECONDS
    if seconds < 0:
        raise ValueError("EXAM_REVIEW_SECONDS must not be negative")
    return timedelta(seconds=seconds)


def reading_exam_window(env: Mapping[str, str] | None = None) -> tuple[timedelta, timedelta]:
    """Return ``(exam_duration, grace_duration)`` for Reading exam mode (§R2, R-03)."""
    settings = load_reading_settings(env)
    return timedelta(seconds=settings.exam_seconds), timedelta(seconds=settings.grace_seconds)


def reading_exam_deadline(start: datetime, exam_duration: timedelta) -> datetime:
    if exam_duration < timedelta(0):
        raise ValueError("negative reading exam duration")
    return start + exam_duration


@dataclass(frozen=True)
class SectionWindow:
    section_no: int
    started_at: datetime | None
    deadline_at: datetime | None
    audio_play_count: int = 0


@dataclass(frozen=True)
class AttemptWindow:
    mode: Mode
    submitted: bool
    current_section: int | None
    section_nos: tuple[int, ...]
    sections: tuple[SectionWindow, ...] = ()
    module: Module = "listening"

    def section(self, number: int) -> SectionWindow:
        found = next((s for s in self.sections if s.section_no == number), None)
        return found or SectionWindow(number, None, None)

    def final_deadline(self, review: timedelta) -> datetime | None:
        """Known once the last section has started (exam only)."""
        if self.mode != "exam":
            return None
        if self.module == "reading":
            deadline = next(
                (s.deadline_at for s in self.sections if s.deadline_at is not None), None
            )
            return None if deadline is None else deadline + review
        last = self.section(max(self.section_nos))
        if last.deadline_at is None:
            return None
        return last.deadline_at + review


def section_deadline(start: datetime, duration_s: float) -> datetime:
    if duration_s < 0:
        raise ValueError("negative audio duration")
    return start + timedelta(seconds=duration_s) + SECTION_GRACE


def check_start(attempt: AttemptWindow, number: int) -> None:
    if attempt.submitted:
        raise ApiError(409, ErrorCode.ATTEMPT_ALREADY_SUBMITTED)
    if number not in attempt.section_nos:
        raise ApiError(409, ErrorCode.SECTION_NOT_STARTED)
    if attempt.module == "reading":
        return  # all chosen reading sections are open from attempt start (§R6)
    if attempt.mode != "exam" or attempt.section(number).started_at is not None:
        return  # practice is free; restarting a started section is a no-op
    earlier = [n for n in attempt.section_nos if n < number]
    if any(attempt.section(n).started_at is None for n in earlier):
        raise ApiError(409, ErrorCode.SECTION_NOT_STARTED)


def can_issue_audio(attempt: AttemptWindow, number: int, now: datetime) -> None:
    if attempt.module == "reading":
        raise ApiError(404, ErrorCode.NOT_FOUND)
    if attempt.submitted:  # review replay: answers are locked, so nothing is left to protect
        if number not in attempt.section_nos:
            raise ApiError(409, ErrorCode.SECTION_NOT_STARTED)
        return
    section = attempt.section(number)
    if number not in attempt.section_nos or section.started_at is None:
        raise ApiError(409, ErrorCode.SECTION_NOT_STARTED)
    if attempt.mode != "exam":
        return
    if (
        number != attempt.current_section
        or section.audio_play_count > 0
        or (section.deadline_at is not None and now >= section.deadline_at)
    ):
        raise ApiError(403, ErrorCode.AUDIO_ALREADY_PLAYED)


def is_reading_editable(
    attempt: AttemptWindow, question_section: int, now: datetime, grace: timedelta
) -> bool:
    """Pure clock rule for Reading answer editability (§R2, R-10)."""
    if attempt.submitted or question_section not in attempt.section_nos:
        return False
    if attempt.mode == "practice":
        return True
    deadline = attempt.section(question_section).deadline_at
    if deadline is None:
        return False
    return now < deadline + grace


def is_editable(
    attempt: AttemptWindow,
    question_section: int,
    now: datetime,
    review: timedelta,
    *,
    reading_grace: timedelta | None = None,
) -> bool:
    if attempt.module == "reading":
        grace = (
            timedelta(seconds=DEFAULT_READING_GRACE_SECONDS)
            if reading_grace is None
            else reading_grace
        )
        return is_reading_editable(attempt, question_section, now, grace)
    if attempt.submitted or question_section not in attempt.section_nos:
        return False
    if attempt.mode == "practice":
        return True
    if attempt.current_section is None or question_section > attempt.current_section:
        return False
    final = attempt.final_deadline(review)
    return final is None or now < final


def load_window(db: Cursor, attempt: Mapping[str, Any]) -> AttemptWindow:
    """Build the rule input for an attempt row already locked by the caller."""
    db.execute(
        """SELECT section_no, started_at, deadline_at, audio_play_count
        FROM attempt_sections WHERE attempt_id = %s ORDER BY section_no""",
        (attempt["id"],),
    )
    return AttemptWindow(
        mode=attempt["mode"],
        submitted=attempt["status"] == "submitted",
        current_section=attempt["current_section"],
        section_nos=tuple(attempt["section_nos"]),
        sections=tuple(
            SectionWindow(r["section_no"], r["started_at"], r["deadline_at"], r["audio_play_count"])
            for r in db.fetchall()
        ),
        module=attempt.get("module", "listening"),
    )


def start_section(db: Cursor, attempt: Mapping[str, Any], number: int, now: datetime) -> None:
    """Idempotent. Listening exam sections get an audio deadline; Reading is a no-op."""
    window = load_window(db, attempt)
    check_start(window, number)
    if window.module == "reading":
        return
    deadline = None
    if attempt["mode"] == "exam":
        db.execute(
            """SELECT a.duration_s FROM sections s JOIN audios a ON a.id = s.audio_id
            WHERE s.test_id = %s AND s.section_no = %s""",
            (attempt["test_id"], number),
        )
        audio = db.fetchone()
        if audio is None:
            raise ApiError(409, ErrorCode.SECTION_NOT_STARTED)
        deadline = section_deadline(now, audio["duration_s"])
    db.execute(
        """INSERT INTO attempt_sections
        (attempt_id, section_no, started_at, deadline_at, audio_play_count)
        VALUES (%s, %s, %s, %s, 0) ON CONFLICT (attempt_id, section_no) DO NOTHING""",
        (attempt["id"], number, now, deadline),
    )
    db.execute(
        """UPDATE attempts SET current_section = greatest(coalesce(current_section, 0), %s),
        updated_at = %s WHERE id = %s""",
        (number, now, attempt["id"]),
    )


def issue_audio[T](
    db: Cursor, attempt: Mapping[str, Any], number: int, now: datetime, sign: Callable[[str], T]
) -> T:
    """Check, sign, then count the play in the same transaction.

    If signing fails the transaction rolls back and the play is not consumed. Review plays
    after submit are not counted.
    """
    window = load_window(db, attempt)
    can_issue_audio(window, number, now)
    db.execute(
        """SELECT a.storage_key FROM sections s JOIN audios a ON a.id = s.audio_id
        WHERE s.test_id = %s AND s.section_no = %s""",
        (attempt["test_id"], number),
    )
    audio = db.fetchone()
    if audio is None:
        raise ApiError(409, ErrorCode.SECTION_NOT_STARTED)
    grant = sign(audio["storage_key"])
    if window.submitted:
        return grant
    db.execute(
        """UPDATE attempt_sections SET audio_play_count = audio_play_count + 1,
        last_audio_url_issued_at = %s, updated_at = %s
        WHERE attempt_id = %s AND section_no = %s""",
        (now, now, attempt["id"], number),
    )
    return grant


def editable_sections(
    db: Cursor, attempt: Mapping[str, Any], now: datetime
) -> Callable[[int], bool]:
    """Hook for L-24 / R-10: which sections' answers may still change at ``now``."""
    window = load_window(db, attempt)
    if window.module == "reading":
        _, grace = reading_exam_window()
        return lambda section_no: is_reading_editable(window, section_no, now, grace)
    review = review_window()
    return lambda section_no: is_editable(window, section_no, now, review)
