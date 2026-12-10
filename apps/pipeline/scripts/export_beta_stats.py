"""Export only aggregate metrics for explicitly selected beta participants.

Usage: DATABASE_URL=... python apps/pipeline/scripts/export_beta_stats.py cohort.txt > stats.csv
"""

import argparse
import csv
import io
import os
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

QUERY = """
WITH cohort AS (
 SELECT id, status, started_at, submitted_at FROM attempts
 WHERE user_id = ANY(%(participants)s::uuid[])
), rows AS (
 SELECT 'cohort' AS scope, NULL::uuid AS question_id, count(*) AS attempts,
   count(*) FILTER (WHERE status='submitted') AS completed,
   avg((status='submitted')::int) AS completion_rate,
   avg(extract(epoch FROM submitted_at-started_at))
     FILTER (WHERE status='submitted') AS mean_seconds,
   NULL::numeric AS accuracy
 FROM cohort
 UNION ALL
 SELECT 'question', a.question_id, count(*), NULL, NULL, NULL,
   avg(a.is_correct::int)
 FROM answers a JOIN cohort c ON c.id=a.attempt_id
 WHERE c.status='submitted' AND a.is_correct IS NOT NULL
 GROUP BY a.question_id
)
SELECT * FROM rows ORDER BY scope, question_id
"""

COLUMNS = (
    "scope",
    "question_id",
    "attempts",
    "completed",
    "completion_rate",
    "mean_seconds",
    "accuracy",
)


class Cursor(Protocol):
    def execute(self, query: str, params: dict[str, object]) -> object: ...
    def fetchall(self) -> list[tuple[Any, ...]]: ...


def export(db: Cursor, participants: list[UUID]) -> str:
    """Aggregate rows as CSV. Learner identifiers never appear in the output."""
    db.execute(QUERY, {"participants": [str(p) for p in participants]})
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    for row in db.fetchall():
        writer.writerow("" if value is None else value for value in row)
    return out.getvalue()


def main() -> None:
    import psycopg

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort", type=Path)
    cohort = parser.parse_args().cohort
    participants = [UUID(line.strip()) for line in cohort.read_text().splitlines() if line.strip()]
    with psycopg.connect(os.environ["DATABASE_URL"]) as connection:
        connection.read_only = True
        with connection.cursor() as cursor:
            print(export(cursor, participants), end="")


if __name__ == "__main__":
    main()
