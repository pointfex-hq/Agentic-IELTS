"""Post-tagging progress persistence. All writes share the caller's transaction."""

from uuid import UUID

from app.deps import Cursor
from app.schemas.http import ProgressSummary


def update_progress(db: Cursor, attempt_id: UUID) -> bool:
    """L-30 / R-13: call after persisting tags for every incorrect answer in this transaction."""
    db.execute(
        """INSERT INTO progress_processed_attempts(attempt_id)
        SELECT id FROM attempts WHERE id=%s AND status='submitted'
        AND EXISTS (SELECT 1 FROM answers WHERE attempt_id=attempts.id)
        AND NOT EXISTS (SELECT 1 FROM answers WHERE attempt_id=attempts.id
            AND (is_correct IS NULL OR (NOT is_correct AND coalesce(cardinality(error_tags),0)=0)))
        ON CONFLICT DO NOTHING RETURNING attempt_id""",
        (attempt_id,),
    )
    if db.fetchone() is None:
        return False
    db.execute(
        """INSERT INTO user_type_stats(user_id,question_type,module,attempted,correct)
        SELECT t.user_id,g.type,tst.module,count(*),count(*) FILTER (WHERE a.is_correct)
        FROM attempts t
        JOIN tests tst ON tst.id=t.test_id
        JOIN answers a ON a.attempt_id=t.id
        JOIN questions q ON q.id=a.question_id
        JOIN question_groups g ON g.id=q.group_id
        WHERE t.id=%s
        GROUP BY t.user_id,g.type,tst.module
        ON CONFLICT (user_id,question_type,module) DO UPDATE SET
        attempted=user_type_stats.attempted+excluded.attempted,
        correct=user_type_stats.correct+excluded.correct,updated_at=now()""",
        (attempt_id,),
    )
    db.execute(
        """INSERT INTO user_error_stats(user_id,error_tag,module,count)
        SELECT t.user_id,tag,tst.module,count(*)
        FROM attempts t
        JOIN tests tst ON tst.id=t.test_id
        JOIN answers a ON a.attempt_id=t.id
        CROSS JOIN LATERAL unnest(a.error_tags) tag
        WHERE t.id=%s
        GROUP BY t.user_id,tag,tst.module
        ON CONFLICT (user_id,error_tag,module) DO UPDATE SET
        count=user_error_stats.count+excluded.count,
        updated_at=now()""",
        (attempt_id,),
    )
    return True


def progress_summary(db: Cursor, user_id: UUID, *, module: str = "listening") -> ProgressSummary:
    db.execute(
        """SELECT question_type,attempted,correct, correct::numeric/nullif(attempted,0)
        AS accuracy FROM user_type_stats WHERE user_id=%s AND module=%s
        ORDER BY accuracy,question_type""",
        (user_id, module),
    )
    all_time = db.fetchall()
    db.execute(
        """WITH recent AS (
            SELECT a.id FROM attempts a
            JOIN tests tst ON tst.id=a.test_id
            WHERE a.user_id=%s AND a.status='submitted' AND tst.module=%s
            ORDER BY a.submitted_at DESC,a.id DESC LIMIT 5
        )
        SELECT g.type AS question_type,count(*) AS attempted,count(*) FILTER (WHERE a.is_correct)
        AS correct,avg(coalesce(a.is_correct,false)::int) AS accuracy FROM recent r
        JOIN answers a ON a.attempt_id=r.id JOIN questions q ON q.id=a.question_id
        JOIN question_groups g ON g.id=q.group_id GROUP BY g.type ORDER BY accuracy,g.type""",
        (user_id, module),
    )
    recent = db.fetchall()
    db.execute(
        """SELECT error_tag,count FROM user_error_stats WHERE user_id=%s AND module=%s
        ORDER BY count DESC,error_tag""",
        (user_id, module),
    )
    tags = db.fetchall()
    db.execute(
        """SELECT a.id,a.raw_score,a.band_estimate,a.submitted_at,a.mode FROM attempts a
        JOIN tests tst ON tst.id=a.test_id
        WHERE a.user_id=%s AND a.status='submitted' AND tst.module=%s
        ORDER BY a.submitted_at DESC,a.id DESC""",
        (user_id, module),
    )
    return ProgressSummary.model_validate(
        {
            "type_accuracy": all_time,
            "recent_type_accuracy": recent,
            "error_tags": {row["error_tag"]: row["count"] for row in tags},
            "history": db.fetchall(),
            "weakest_types": [row["question_type"] for row in all_time if row["attempted"] >= 10],
        }
    )
