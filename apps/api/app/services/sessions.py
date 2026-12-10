# ruff: noqa: E501
"""Listening catalog and sessions. Supply a psycopg dict-row cursor in one transaction.

The caller obtains user_id from L-21. Session creation serializes on the learner
row so concurrent retries cannot create two in-progress sessions.
"""

from typing import Any, Protocol
from uuid import UUID

from listening_core.schemas.question_bank import GroupPublic, Question


class Cursor(Protocol):
    def execute(self, query: str, params: tuple[object, ...] = ()) -> object: ...
    def fetchone(self) -> dict[str, Any] | None: ...
    def fetchall(self) -> list[dict[str, Any]]: ...


class SessionError(ValueError):
    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


def catalog(db: Cursor) -> list[dict[str, Any]]:
    db.execute("""SELECT t.id,t.title,count(DISTINCT s.id) AS section_count,
        coalesce(array_agg(DISTINCT g.type ORDER BY g.type) FILTER (WHERE g.type IS NOT NULL),'{}') AS question_types
        FROM tests t LEFT JOIN sections s ON s.test_id=t.id
        LEFT JOIN question_groups g ON g.section_id=s.id WHERE t.status='published'
        GROUP BY t.id ORDER BY t.title,t.id""")
    return db.fetchall()


def test_detail(db: Cursor, test_id: UUID) -> dict[str, Any]:
    entry = next((row for row in catalog(db) if row["id"] == test_id), None)
    if entry is None:
        raise SessionError(404, "test_not_found")
    db.execute(
        "SELECT section_no,instructions FROM sections WHERE test_id=%s ORDER BY section_no",
        (test_id,),
    )
    return {**entry, "sections": db.fetchall()}


def owned_attempt(db: Cursor, user_id: UUID, attempt_id: UUID) -> dict[str, Any]:
    db.execute(
        "SELECT id,test_id,user_id,mode,status,section_nos FROM attempts WHERE id=%s FOR UPDATE",
        (attempt_id,),
    )
    row = db.fetchone()
    if row is None:
        raise SessionError(404, "attempt_not_found")
    if row["user_id"] != user_id:
        raise SessionError(403, "forbidden")
    return row


def start_attempt(
    db: Cursor, user_id: UUID, test_id: UUID, mode: str, section_nos: list[int] | None
) -> UUID:
    detail = test_detail(db, test_id)
    available = [s["section_no"] for s in detail["sections"]]
    chosen = available if section_nos is None else sorted(section_nos)
    if (
        mode not in {"exam", "practice"}
        or not chosen
        or len(chosen) != len(set(chosen))
        or not set(chosen) <= set(available)
        or (mode == "exam" and chosen != [1, 2, 3, 4])
    ):
        raise SessionError(422, "invalid_sections")
    db.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (user_id,))
    if db.fetchone() is None:
        raise SessionError(403, "forbidden")
    db.execute(
        """SELECT id FROM attempts WHERE user_id=%s AND test_id=%s AND mode=%s
        AND status='in_progress' ORDER BY started_at LIMIT 1""",
        (user_id, test_id, mode),
    )
    row = db.fetchone()
    if row:
        return UUID(str(row["id"]))
    db.execute(
        """INSERT INTO attempts(user_id,test_id,mode,section_nos,status,started_at,current_section)
        VALUES (%s,%s,%s,%s,'in_progress',now(),%s) RETURNING id""",
        (user_id, test_id, mode, chosen, chosen[0]),
    )
    result = db.fetchone()
    assert result is not None
    return UUID(str(result["id"]))


def start_section(db: Cursor, user_id: UUID, attempt_id: UUID, number: int) -> None:
    attempt = owned_attempt(db, user_id, attempt_id)
    if attempt["status"] != "in_progress" or number not in attempt["section_nos"]:
        raise SessionError(409, "section_not_started")
    db.execute(
        """INSERT INTO attempt_sections(attempt_id,section_no,started_at,audio_play_count)
        VALUES (%s,%s,now(),0) ON CONFLICT (attempt_id,section_no) DO NOTHING""",
        (attempt_id, number),
    )


def attempt_state(db: Cursor, user_id: UUID, attempt_id: UUID) -> dict[str, Any]:
    attempt = owned_attempt(db, user_id, attempt_id)
    db.execute(
        """SELECT s.id,s.section_no,s.instructions,a.started_at,a.deadline_at FROM sections s
        LEFT JOIN attempt_sections a ON a.section_no=s.section_no AND a.attempt_id=%s
        WHERE s.test_id=%s AND s.section_no=ANY(%s) ORDER BY s.section_no""",
        (attempt_id, attempt["test_id"], attempt["section_nos"]),
    )
    sections = db.fetchall()
    for section in sections:
        db.execute(
            """SELECT id,type,instructions,word_limit,options,n_correct,allow_reuse,image_key,template
            FROM question_groups WHERE section_id=%s ORDER BY position,id""",
            (section.pop("id"),),
        )
        groups = db.fetchall()
        for group in groups:
            db.execute(
                """SELECT id,number,prompt,correct_answer,accepted_answers,evidence,difficulty,status
                FROM questions WHERE group_id=%s ORDER BY number""",
                (group["id"],),
            )
            group["questions"] = [
                Question.model_validate({**row, "type": group["type"]}).to_public()
                for row in db.fetchall()
            ]
        section["groups"] = [GroupPublic.model_validate(g).model_dump(mode="json") for g in groups]
    db.execute(
        "SELECT question_id,response FROM answers WHERE attempt_id=%s ORDER BY question_id",
        (attempt_id,),
    )
    return {
        **{key: attempt[key] for key in ("id", "test_id", "mode", "status")},
        "sections": sections,
        "answers": db.fetchall(),
    }
