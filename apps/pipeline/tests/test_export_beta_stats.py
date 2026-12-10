"""export_beta_stats on a seeded PostgreSQL schema that is rolled back afterwards."""

import csv
import importlib.util
import os
from types import ModuleType
from uuid import uuid4

import psycopg
import pytest

SCRIPT = "apps/pipeline/scripts/export_beta_stats.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("export_beta_stats", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.skipif("DATABASE_URL" not in os.environ, reason="needs PostgreSQL")
def test_export_contains_only_cohort_aggregates() -> None:
    export = _load().export
    user, other, question, attempt = (uuid4() for _ in range(4))
    schema = "beta_" + uuid4().hex
    with psycopg.connect(os.environ["DATABASE_URL"]) as connection:
        try:
            with connection.cursor() as db:
                db.execute(f"CREATE SCHEMA {schema}")
                db.execute(f"SET LOCAL search_path TO {schema}")
                db.execute(
                    "CREATE TABLE users(id uuid, email text);"
                    "CREATE TABLE attempts(id uuid, user_id uuid, status text,"
                    " started_at timestamptz, submitted_at timestamptz);"
                    "CREATE TABLE answers(attempt_id uuid, question_id uuid, is_correct boolean)"
                )
                db.execute(
                    "INSERT INTO users VALUES (%s,'learner@example.test'),"
                    " (%s,'other@example.test')",
                    (user, other),
                )
                db.execute(
                    "INSERT INTO attempts VALUES"
                    " (%s,%s,'submitted','2026-01-01','2026-01-01 00:02'),"
                    " (gen_random_uuid(),%s,'in_progress',now(),null),"
                    " (gen_random_uuid(),%s,'submitted',now(),now())",
                    (attempt, user, user, other),
                )
                db.execute("INSERT INTO answers VALUES (%s,%s,true)", (attempt, question))
                result = export(db, [user])
        finally:
            connection.rollback()

    total, item = csv.DictReader(result.splitlines())
    assert total["scope"] == "cohort" and total["attempts"] == "2"
    assert float(total["completion_rate"]) == 0.5
    assert float(total["mean_seconds"]) == 120
    assert item["question_id"] == str(question) and float(item["accuracy"]) == 1
    assert "@" not in result
    assert str(user) not in result and str(other) not in result
