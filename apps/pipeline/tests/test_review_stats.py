"""Review totals on a seeded PostgreSQL schema isolated to one connection."""

import os
from pathlib import Path
from runpy import run_path
from uuid import uuid4

import psycopg
import pytest


@pytest.mark.skipif("DATABASE_URL" not in os.environ, reason="needs PostgreSQL")
def test_reports_review_progress_and_reasons_per_test() -> None:
    script = run_path(str(Path(__file__).resolve().parents[1] / "scripts/review_stats.py"))
    read_stats = script["read_stats"]
    format_report = script["format_report"]
    mixed_id, published_id, empty_id = (uuid4() for _ in range(3))
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        db.execute(
            """
            CREATE TEMP TABLE tests (
                id uuid PRIMARY KEY, title text NOT NULL, status text NOT NULL
            );
            CREATE TEMP TABLE questions (
                test_id uuid NOT NULL REFERENCES tests, status text NOT NULL,
                reject_reason text, created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL
            )
            """
        )
        with db.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO tests VALUES (%s, %s, %s)",
                [
                    (mixed_id, "A mixed review", "draft"),
                    (published_id, "B published", "published"),
                    (empty_id, "C awaiting questions", "draft"),
                ],
            )
            cursor.executemany(
                """
                INSERT INTO questions
                VALUES (%s, %s, %s, '2026-01-01T00:00:00Z',
                    '2026-01-01T00:00:00Z'::timestamptz + %s * interval '1 second')
                """,
                [
                    (mixed_id, "approved", "stale reason", 60),
                    (mixed_id, "rejected", "ambiguous", 120),
                    (mixed_id, "rejected", " ambiguous ", 180),
                    (mixed_id, "rejected", "copies_transcript", 240),
                    (mixed_id, "rejected", " ", -1),
                    (mixed_id, "draft", None, 450),
                    (mixed_id, "validated", None, 500),
                    (published_id, "approved", None, 0),
                ],
            )

        mixed, published, empty = read_stats(db)
        assert (mixed.test_id, published.test_id, empty.test_id) == (
            mixed_id,
            published_id,
            empty_id,
        )
        assert (mixed.approved, mixed.rejected, mixed.pending) == (1, 4, 2)
        assert (published.approved, published.rejected, published.pending) == (1, 0, 0)
        assert (empty.approved, empty.rejected, empty.pending) == (0, 0, 0)
        assert mixed.mean_elapsed_seconds == 150
        assert published.mean_elapsed_seconds == 0
        assert empty.mean_elapsed_seconds is None
        assert read_stats(db, test_ids=[mixed_id]) == [mixed]
        assert read_stats(db, test_ids=[empty_id, mixed_id]) == [mixed, empty]
        assert read_stats(db, test_ids=[uuid4()]) == []

    report = format_report([mixed, published, empty])
    assert "Approved 1  Rejected 4  Pending 2" in report
    assert "'ambiguous' (2), Unspecified (1), 'copies_transcript' (1)" in report
    assert "stale reason" not in report
    assert "elapsed for approved/rejected items  150.0 s" in report
    assert "elapsed for approved/rejected items  unavailable" in report
    assert "Per-reviewer counts unavailable" in report
    assert "Active review time unavailable" in report
    assert format_report([]) == "No matching tests."
