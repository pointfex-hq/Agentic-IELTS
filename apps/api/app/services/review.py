"""Post-submit review data for the feedback page (MASTER_CONTEXT §4, §7).

The transcript holds every answer, so it is served only for a submitted attempt and only for
the sections that attempt contains. Runs inside the caller's transaction.
"""

import logging
from uuid import UUID

from pydantic import ValidationError

from app.deps import Cursor
from app.errors import ApiError, ErrorCode
from app.schemas.http import SectionTranscript, TranscriptLine
from app.services.sessions import owned_attempt
from listening_core.schemas.transcript import Transcript

logger = logging.getLogger("app.review")


def section_transcript(
    db: Cursor, user_id: UUID, attempt_id: UUID, number: int
) -> SectionTranscript:
    attempt = owned_attempt(db, user_id, attempt_id)
    if attempt.get("module") == "reading":
        raise ApiError(404, ErrorCode.NOT_FOUND)
    if attempt["status"] != "submitted":
        raise ApiError(409, ErrorCode.ATTEMPT_NOT_SUBMITTED)
    if number not in attempt["section_nos"]:
        raise ApiError(409, ErrorCode.SECTION_NOT_STARTED)
    db.execute(
        """SELECT tr.audio_id, tr.source, tr.segments FROM sections s
        JOIN transcripts tr ON tr.audio_id = s.audio_id
        WHERE s.test_id = %s AND s.section_no = %s""",
        (attempt["test_id"], number),
    )
    row = db.fetchone()
    if row is None:
        raise ApiError(404, ErrorCode.NOT_FOUND)
    try:
        transcript = Transcript.model_validate(row)
    except ValidationError:
        logger.warning("transcript unreadable audio=%s", row["audio_id"])
        raise ApiError(404, ErrorCode.NOT_FOUND) from None
    return SectionTranscript(
        section_no=number,
        segments=[
            TranscriptLine(start_s=s.start_s, end_s=s.end_s, speaker=s.speaker, text=s.text)
            for s in transcript.segments
        ],
    )
