# ruff: noqa: E501
"""Post-tagging progress persistence. All writes share the caller's transaction."""

from typing import Any, Protocol
from uuid import UUID


class ProgressCursor(Protocol):
    def execute(self, query: str, params: tuple[object, ...]) -> object: ...
    def fetchone(self) -> dict[str, Any] | None: ...
    def fetchall(self) -> list[dict[str, Any]]: ...


def update_progress(db: ProgressCursor, attempt_id: UUID) -> bool:
    db.execute(
        """INSERT INTO progress_processed_attempts(attempt_id)
        SELECT id FROM attempts WHERE id=%s AND status='submitted'
        ON CONFLICT DO NOTHING RETURNING attempt_id""",
        (attempt_id,),
    )
    if db.fetchone() is None:
        return False
    db.execute(
        """INSERT INTO user_type_stats(user_id,question_type,attempted,correct)
        SELECT t.user_id,g.type,count(*),count(*) FILTER (WHERE a.is_correct)
        FROM attempts t JOIN answers a ON a.attempt_id=t.id JOIN questions q ON q.id=a.question_id
        JOIN question_groups g ON g.id=q.group_id WHERE t.id=%s GROUP BY t.user_id,g.type
        ON CONFLICT (user_id,question_type) DO UPDATE SET
        attempted=user_type_stats.attempted+excluded.attempted,
        correct=user_type_stats.correct+excluded.correct,updated_at=now()""",
        (attempt_id,),
    )
    db.execute(
        """INSERT INTO user_error_stats(user_id,error_tag,count)
        SELECT t.user_id,tag,count(*) FROM attempts t JOIN answers a ON a.attempt_id=t.id
        CROSS JOIN LATERAL unnest(a.error_tags) tag WHERE t.id=%s GROUP BY t.user_id,tag
        ON CONFLICT (user_id,error_tag) DO UPDATE SET count=user_error_stats.count+excluded.count,
        updated_at=now()""",
        (attempt_id,),
    )
    return True


def progress_summary(db: ProgressCursor, user_id: UUID) -> dict[str, list[dict[str, Any]]]:
    db.execute(
        """SELECT question_type,attempted,correct, correct::numeric/nullif(attempted,0)
        AS accuracy FROM user_type_stats WHERE user_id=%s ORDER BY accuracy,question_type""",
        (user_id,),
    )
    all_time = db.fetchall()
    db.execute(
        """WITH recent AS (SELECT id FROM attempts WHERE user_id=%s AND status='submitted'
        ORDER BY submitted_at DESC,id DESC LIMIT 5)
        SELECT g.type AS question_type,count(*) AS attempted,count(*) FILTER (WHERE a.is_correct)
        AS correct,avg(coalesce(a.is_correct,false)::int) AS accuracy FROM recent r
        JOIN answers a ON a.attempt_id=r.id JOIN questions q ON q.id=a.question_id
        JOIN question_groups g ON g.id=q.group_id GROUP BY g.type ORDER BY accuracy,g.type""",
        (user_id,),
    )
    recent = db.fetchall()
    db.execute(
        "SELECT error_tag,count FROM user_error_stats WHERE user_id=%s ORDER BY count DESC,error_tag",
        (user_id,),
    )
    tags = db.fetchall()
    db.execute(
        """SELECT id,raw_score,band_estimate,submitted_at,mode FROM attempts
        WHERE user_id=%s AND status='submitted' ORDER BY submitted_at DESC,id DESC""",
        (user_id,),
    )
    return {
        "type_accuracy": all_time,
        "last_five": recent,
        "error_tags": tags,
        "history": db.fetchall(),
        "weakest_types": [row for row in all_time if row["attempted"] >= 10],
    }
