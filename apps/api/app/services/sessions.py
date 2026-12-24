"""Listening catalog and sessions. All functions run inside the caller's transaction.

Learner-facing rows are built only from public columns. Private marking fields
(correct_answer, accepted_answers, evidence, distractor_note) are never selected here.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.deps import Cursor
from app.errors import ApiError, ErrorCode
from app.services import modes
from listening_core.schemas.question_bank import GroupPublic, QuestionPublic
from listening_core.schemas.reading import PassagePublic

ALL_SECTIONS = [1, 2, 3, 4]
ALL_SECTIONS_BY_MODULE: dict[str, list[int]] = {
    "listening": [1, 2, 3, 4],
    "reading": [1, 2, 3],
}

_CATALOG = """
SELECT t.id, t.title, t.module, t.exam_type, count(DISTINCT s.id) AS section_count,
  coalesce(array_agg(DISTINCT g.type::text ORDER BY g.type::text)
           FILTER (WHERE g.type IS NOT NULL), '{{}}') AS question_types
FROM tests t
LEFT JOIN sections s ON s.test_id = t.id
LEFT JOIN question_groups g ON g.section_id = s.id
WHERE t.status = 'published' {where}
GROUP BY t.id ORDER BY t.title, t.id
"""


def catalog(
    db: Cursor, *, module: str = "listening", exam_type: str | None = None
) -> list[dict[str, Any]]:
    clauses = ["AND t.module = %s"]
    params: list[Any] = [module]
    if exam_type is not None:
        clauses.append("AND t.exam_type = %s")
        params.append(exam_type)
    db.execute(_CATALOG.format(where=" ".join(clauses)), tuple(params))
    return db.fetchall()


def test_detail(db: Cursor, test_id: UUID) -> dict[str, Any]:
    db.execute(_CATALOG.format(where="AND t.id = %s"), (test_id,))
    entry = db.fetchone()
    if entry is None:
        raise ApiError(404, ErrorCode.TEST_NOT_FOUND)
    db.execute(
        """SELECT s.section_no, s.instructions, p.title AS title,
          count(DISTINCT q.id)::int AS n_questions,
          coalesce(array_agg(DISTINCT g.type::text ORDER BY g.type::text)
                   FILTER (WHERE g.type IS NOT NULL), '{}') AS question_types
        FROM sections s
        LEFT JOIN passages p ON p.id = s.passage_id
        LEFT JOIN question_groups g ON g.section_id = s.id
        LEFT JOIN questions q ON q.group_id = g.id
        WHERE s.test_id = %s
        GROUP BY s.id, p.title
        ORDER BY s.section_no""",
        (test_id,),
    )
    return {**entry, "sections": db.fetchall()}


def owned_attempt(db: Cursor, user_id: UUID, attempt_id: UUID) -> dict[str, Any]:
    """Lock the attempt row for the rest of the transaction."""
    db.execute(
        """SELECT a.id, a.test_id, a.user_id, a.mode, a.status, a.section_nos,
                  a.current_section, t.module, t.exam_type
        FROM attempts a
        JOIN tests t ON t.id = a.test_id
        WHERE a.id = %s FOR UPDATE OF a""",
        (attempt_id,),
    )
    row = db.fetchone()
    if row is None:
        raise ApiError(404, ErrorCode.ATTEMPT_NOT_FOUND)
    if row["user_id"] != user_id:
        raise ApiError(403, ErrorCode.FORBIDDEN)
    return row


def choose_sections(
    mode: str,
    available: list[int],
    requested: list[int] | None,
    *,
    module: str = "listening",
) -> list[int]:
    chosen = sorted(available if requested is None else requested)
    required = ALL_SECTIONS_BY_MODULE.get(module, ALL_SECTIONS)
    if (
        not chosen
        or len(chosen) != len(set(chosen))
        or not set(chosen) <= set(available)
        or (mode == "exam" and chosen != required)
    ):
        raise ApiError(422, ErrorCode.INVALID_SECTIONS)
    return chosen


def start_attempt(
    db: Cursor,
    user_id: UUID,
    test_id: UUID,
    mode: str,
    section_nos: list[int] | None,
    *,
    now: datetime | None = None,
) -> UUID:
    """Create an attempt, or return the in-progress one for the same user, test and mode."""
    detail = test_detail(db, test_id)
    module = str(detail["module"])
    chosen = choose_sections(
        mode, [s["section_no"] for s in detail["sections"]], section_nos, module=module
    )
    # Serialize per learner so concurrent retries cannot create two in-progress attempts.
    db.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (user_id,))
    if db.fetchone() is None:
        raise ApiError(401, ErrorCode.NOT_AUTHENTICATED)
    db.execute(
        """SELECT id FROM attempts WHERE user_id = %s AND test_id = %s AND mode = %s
        AND status = 'in_progress' ORDER BY started_at, id LIMIT 1""",
        (user_id, test_id, mode),
    )
    row = db.fetchone()
    if row is not None:
        return UUID(str(row["id"]))
    started_at = datetime.now(UTC) if now is None else now
    current_section = chosen[0] if module == "reading" else None
    db.execute(
        """INSERT INTO attempts
        (user_id, test_id, mode, section_nos, current_section, status, started_at)
        VALUES (%s, %s, %s, %s, %s, 'in_progress', %s) RETURNING id""",
        (user_id, test_id, mode, chosen, current_section, started_at),
    )
    created = db.fetchone()
    if created is None:
        raise RuntimeError("attempt insert returned no row")
    attempt_id = UUID(str(created["id"]))
    if module == "reading":
        deadline_at: datetime | None = None
        if mode == "exam":
            exam_duration, _ = modes.reading_exam_window()
            deadline_at = modes.reading_exam_deadline(started_at, exam_duration)
        for sec_no in chosen:
            db.execute(
                """INSERT INTO attempt_sections
                (attempt_id, section_no, started_at, deadline_at, audio_play_count)
                VALUES (%s, %s, %s, %s, 0) ON CONFLICT (attempt_id, section_no) DO NOTHING""",
                (attempt_id, sec_no, started_at, deadline_at),
            )
    return attempt_id


def start_section(db: Cursor, user_id: UUID, attempt_id: UUID, number: int, now: datetime) -> None:
    """Idempotent: a second call keeps the first started_at and deadline (rules: L-23, R-10)."""
    modes.start_section(db, owned_attempt(db, user_id, attempt_id), number, now)


def _sections(db: Cursor, attempt: dict[str, Any]) -> list[dict[str, Any]]:
    db.execute(
        """SELECT s.id, s.section_no, s.instructions, w.started_at, w.deadline_at,
                  p.id AS passage_id, p.section_no AS passage_section_no,
                  p.title AS passage_title, p.texts AS passage_texts,
                  p.glossary AS passage_glossary
        FROM sections s
        LEFT JOIN attempt_sections w ON w.section_no = s.section_no AND w.attempt_id = %s
        LEFT JOIN passages p ON p.id = s.passage_id
        WHERE s.test_id = %s AND s.section_no = ANY(%s) ORDER BY s.section_no""",
        (attempt["id"], attempt["test_id"], attempt["section_nos"]),
    )
    sections = db.fetchall()
    section_ids = [s["id"] for s in sections]
    db.execute(
        """SELECT id, section_id, type::text AS type, instructions, word_limit, options,
        n_correct, allow_reuse, image_key, template
        FROM question_groups WHERE section_id = ANY(%s) ORDER BY position, id""",
        (section_ids,),
    )
    groups = db.fetchall()
    db.execute(
        """SELECT q.id, q.group_id, q.number, q.prompt FROM questions q
        WHERE q.group_id = ANY(%s) ORDER BY q.number""",
        ([g["id"] for g in groups],),
    )
    questions: dict[UUID, list[QuestionPublic]] = {}
    types = {g["id"]: g["type"] for g in groups}
    for row in db.fetchall():
        group_id = row.pop("group_id")
        questions.setdefault(group_id, []).append(
            QuestionPublic.model_validate({**row, "type": types[group_id]})
        )
    by_section: dict[UUID, list[GroupPublic]] = {}
    for group in groups:
        section_id = group.pop("section_id")
        by_section.setdefault(section_id, []).append(
            GroupPublic.model_validate({**group, "questions": questions.get(group["id"], [])})
        )
    result: list[dict[str, Any]] = []
    for s in sections:
        passage_payload: dict[str, Any] | None = None
        if attempt.get("module") == "reading" and s["passage_id"] is not None:
            passage_payload = PassagePublic.model_validate(
                {
                    "id": s["passage_id"],
                    "section_no": s["passage_section_no"],
                    "title": s["passage_title"],
                    "texts": s["passage_texts"],
                    "glossary": s["passage_glossary"],
                }
            ).model_dump(mode="json")
        result.append(
            {
                "section_no": s["section_no"],
                "instructions": s["instructions"],
                "started_at": s["started_at"],
                "deadline_at": s["deadline_at"],
                "passage": passage_payload,
                "groups": [g.model_dump(mode="json") for g in by_section.get(s["id"], [])],
            }
        )
    return result


def attempt_state(
    db: Cursor, user_id: UUID, attempt_id: UUID, *, now: datetime | None = None
) -> dict[str, Any]:
    attempt = owned_attempt(db, user_id, attempt_id)
    db.execute(
        """SELECT question_id, response, saved_at FROM answers
        WHERE attempt_id = %s AND response <> 'null'::jsonb ORDER BY question_id""",
        (attempt_id,),
    )
    answers = db.fetchall()
    sections = _sections(db, attempt)
    deadline_at: datetime | None = None
    if attempt.get("module") == "reading" and attempt["mode"] == "exam":
        deadline_at = next(
            (s["deadline_at"] for s in sections if s["deadline_at"] is not None), None
        )
    return {
        "id": attempt["id"],
        "test_id": attempt["test_id"],
        "module": attempt["module"],
        "exam_type": attempt["exam_type"],
        "mode": attempt["mode"],
        "status": attempt["status"],
        "current_section": attempt["current_section"],
        "deadline_at": deadline_at,
        "server_now": datetime.now(UTC) if now is None else now,
        "sections": sections,
        "answers": answers,
    }


def section_state(
    db: Cursor,
    user_id: UUID,
    attempt_id: UUID,
    number: int,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    state = attempt_state(db, user_id, attempt_id, now=now)
    return next(s for s in state["sections"] if s["section_no"] == number)
