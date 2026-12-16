"""Summarize human review progress in the Listening question bank."""

import argparse
import os
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

import psycopg
from psycopg import Connection
from psycopg.rows import TupleRow, class_row

QUERY = """
SELECT t.id AS test_id, t.title, t.status,
       count(*) FILTER (WHERE q.status = 'approved') AS approved,
       count(*) FILTER (WHERE q.status = 'rejected') AS rejected,
       count(*) FILTER (WHERE q.status IN ('draft', 'validated')) AS pending,
       coalesce(
           array_agg(nullif(btrim(q.reject_reason), '') ORDER BY q.reject_reason)
               FILTER (WHERE q.status = 'rejected'),
           ARRAY[]::text[]
       ) AS reject_reasons,
       (
           avg(extract(epoch FROM q.updated_at - q.created_at))
           FILTER (
               WHERE q.status IN ('approved', 'rejected') AND q.updated_at >= q.created_at
           )
       )::double precision AS mean_elapsed_seconds
FROM tests AS t
LEFT JOIN questions AS q ON t.id = q.test_id
WHERE %(test_ids)s::uuid[] IS NULL OR t.id = ANY(%(test_ids)s::uuid[])
GROUP BY t.id, t.title, t.status
ORDER BY t.title, t.id
"""


@dataclass(frozen=True)
class TestReviewStats:
    test_id: UUID
    title: str
    status: str
    approved: int
    rejected: int
    pending: int
    reject_reasons: list[str | None]
    mean_elapsed_seconds: float | None


def read_stats(
    db: Connection[TupleRow], *, test_ids: Sequence[UUID] | None = None
) -> list[TestReviewStats]:
    """Read counts and reasons together so all fields share a database snapshot.

    ``test_ids`` limits the report to those tests; ``None`` reports every test.
    """
    with db.cursor(row_factory=class_row(TestReviewStats)) as cursor:
        selected = list(test_ids) if test_ids is not None else None
        cursor.execute(QUERY, {"test_ids": selected})
        return cursor.fetchall()


def format_report(tests: Sequence[TestReviewStats]) -> str:
    """Show stored counts and the time metric supported by the current schema."""
    blocks = []
    for test in tests:
        counts = Counter(test.reject_reasons)
        ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0] or ""))
        reasons = ", ".join(
            f"{reason!r} ({count})" if reason is not None else f"Unspecified ({count})"
            for reason, count in ranked
        )
        elapsed = (
            "unavailable"
            if test.mean_elapsed_seconds is None
            else f"{test.mean_elapsed_seconds:.1f} s"
        )
        blocks.append(
            "\n".join(
                (
                    f"{test.title!r} [{test.test_id}] ({test.status})",
                    f"  Approved {test.approved}  Rejected {test.rejected}  Pending {test.pending}",
                    f"  Top rejection reasons  {reasons or 'none'}",
                    "  Mean creation-to-last-update elapsed for approved/rejected items  "
                    f"{elapsed}",
                    "  Per-reviewer counts unavailable (requires reviewer IDs)",
                    "  Active review time unavailable (requires review start and finish times)",
                )
            )
        )
    return "\n\n".join(blocks) if blocks else "No matching tests."


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--test-id",
        dest="test_ids",
        metavar="UUID",
        type=UUID,
        action="append",
        help="Report this test; repeat for several. Default: every test.",
    )
    args = parser.parse_args()
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        parser.error("set DATABASE_URL to the Listening database")
    with psycopg.connect(database_url) as db:
        db.read_only = True
        print(format_report(read_stats(db, test_ids=args.test_ids)))


if __name__ == "__main__":
    main()
