"""Export only aggregate metrics for explicitly selected beta participants."""

import argparse
import subprocess
from pathlib import Path
from uuid import UUID

QUERY = """
WITH cohort AS (
 SELECT id, status, started_at, submitted_at FROM attempts
 WHERE user_id = ANY(string_to_array(:'participants', ',')::uuid[])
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
SELECT * FROM rows ORDER BY scope, question_id;
"""


def export(participants: list[UUID]) -> str:
    """Use a single snapshot and let libpq read credentials from its environment."""
    return subprocess.run(
        [
            "psql",
            "-X",
            "--csv",
            "-q",
            "-v",
            "ON_ERROR_STOP=1",
            "-v",
            "participants=" + ",".join(map(str, participants)),
        ],
        input=QUERY,
        text=True,
        check=True,
        capture_output=True,
    ).stdout


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort", type=Path)
    cohort = parser.parse_args().cohort
    print(
        export([UUID(line.strip()) for line in cohort.read_text().splitlines() if line.strip()]),
        end="",
    )
