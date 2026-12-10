"""Integration check using a temporary schema in a disposable PostgreSQL database."""
import csv
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

def test_beta_export_contains_only_selected_aggregates(tmp_path: Path) -> None:
    schema = "beta_" + uuid4().hex
    user, other, question, attempt = (uuid4() for _ in range(4))
    env = dict(os.environ, PGOPTIONS=f"-c search_path={schema}")
    def sql(statement: str) -> None:
        subprocess.run(["psql","-X","-v","ON_ERROR_STOP=1","-c",statement],env=env,check=True)
    sql(f"CREATE SCHEMA {schema}")
    try:
        sql(f"""
        CREATE TABLE attempts(id uuid,user_id uuid,status text,started_at timestamp,submitted_at timestamp);
        CREATE TABLE answers(attempt_id uuid,question_id uuid,is_correct boolean);
        INSERT INTO attempts VALUES ('{attempt}','{user}','submitted','2026-01-01','2026-01-01 00:02'),
          (gen_random_uuid(),'{user}','in_progress',now(),null),
          (gen_random_uuid(),'{other}','submitted',now(),now());
        INSERT INTO answers VALUES ('{attempt}','{question}',true);
        """)
        cohort = tmp_path / "cohort"
        cohort.write_text(str(user))
        result = subprocess.check_output([sys.executable,"apps/pipeline/scripts/export_beta_stats.py",str(cohort)],env=env,text=True)
        total, item = csv.DictReader(result.splitlines())
        assert total["attempts"]=="2" and float(total["completion_rate"])==0.5
        assert float(total["mean_seconds"])==120
        assert item["question_id"]==str(question) and float(item["accuracy"])==1
        assert "@" not in result and str(user) not in result and str(other) not in result
    finally:
        sql(f"DROP SCHEMA {schema} CASCADE")
