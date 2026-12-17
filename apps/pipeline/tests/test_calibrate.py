"""calibrate.py: statistics on small hand-computed datasets, the report, the patch, the load."""

import importlib.util
import os
from collections import Counter
from math import sqrt
from pathlib import Path
from types import ModuleType
from typing import Any
from uuid import uuid4

import psycopg
import pytest

SCRIPT = "apps/pipeline/scripts/calibrate.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("calibrate", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cal = _load()

USER_A, USER_B, USER_C, USER_D = (uuid4() for _ in range(4))
ATTEMPTS = {name: uuid4() for name in "ABCD"}
Q1, Q2, Q3 = uuid4(), uuid4(), uuid4()
# Hand-computed: right answers per attempt for q1, q2, q3 (all in section 1 of "Test 1").
#   A: 1 1 1 (3)   B: 1 1 0 (2)   C: 0 1 0 (1)   D: 0 0 1 (1)
# q1: p = .50, rest A2 B1 C1 D1 -> r = 1/sqrt(3)
# q2: p = .75, rest A2 B1 C0 D1 -> covariance 0 -> r = 0
# q3: p = .50, rest A2 B2 C1 D0 -> r = -1/sqrt(11): negative discrimination
GRID = {"A": (1, 1, 1), "B": (1, 1, 0), "C": (0, 1, 0), "D": (0, 0, 1)}


def _answers() -> list[Any]:
    return [
        cal.Answer(ATTEMPTS[name], question, "Test 1", 1, number, "form_completion", 3, bool(ok))
        for name, row in GRID.items()
        for number, (question, ok) in enumerate(zip((Q1, Q2, Q3), row, strict=True), start=1)
    ]


# --------------------------------------------------------------------------- statistics


def test_point_biserial_on_hand_computed_data() -> None:
    assert cal.point_biserial([1, 1, 0, 0], [2, 1, 1, 1]) == pytest.approx(1 / sqrt(3))
    assert cal.point_biserial([1, 1, 1, 0], [2, 1, 0, 1]) == pytest.approx(0.0)
    assert cal.point_biserial([1, 0, 0, 1], [2, 2, 1, 0]) == pytest.approx(-1 / sqrt(11))
    assert cal.point_biserial([1, 0], [5, 3]) == pytest.approx(1.0)


def test_point_biserial_is_undefined_without_variance() -> None:
    assert cal.point_biserial([1, 1, 1], [3, 1, 2]) is None  # everyone right
    assert cal.point_biserial([0, 1, 0], [2, 2, 2]) is None  # same rest score
    assert cal.point_biserial([1], [3]) is None
    assert cal.point_biserial([], []) is None
    with pytest.raises(ValueError):
        cal.point_biserial([1, 0], [1])


def test_question_stats_use_the_rest_score() -> None:
    stats = cal.question_stats(_answers())
    assert [(row.number, row.n, row.p) for row in stats] == [(1, 4, 0.5), (2, 4, 0.75), (3, 4, 0.5)]
    assert stats[0].discrimination == pytest.approx(1 / sqrt(3))
    assert stats[1].discrimination == pytest.approx(0.0)
    assert stats[2].discrimination == pytest.approx(-1 / sqrt(11))
    assert [row.flags for row in stats] == [(), (), ("negative_discrimination",)]


def test_flags() -> None:
    assert cal.flags_for(0.10, 0.3) == ("too_hard",)
    assert cal.flags_for(0.15, 0.3) == ()  # the limits themselves are fine
    assert cal.flags_for(0.95, 0.3) == ()
    assert cal.flags_for(0.96, None) == ("too_easy",)
    assert cal.flags_for(0.05, -0.2) == ("too_hard", "negative_discrimination")
    assert cal.flags_for(0.5, 0.0) == ()


def test_suggested_difficulty_follows_the_v0_cuts() -> None:
    cases = {1.0: 1, 0.85: 1, 0.84: 2, 0.70: 2, 0.69: 3, 0.50: 3, 0.49: 4, 0.30: 4, 0.29: 5, 0.0: 5}
    assert {p: cal.suggested_difficulty(p) for p in cases} == cases


def test_difficulty_updates_need_enough_answers_and_a_two_step_gap() -> None:
    def row(difficulty: int, n: int, p: float) -> Any:
        return cal.QuestionStats(uuid4(), "Test 1", 1, "matching", difficulty, n, p, None)

    rows = [
        row(1, 10, 0.20),  # suggested 5, gap 4 -> update
        row(3, 10, 0.60),  # suggested 3 -> nothing
        row(2, 10, 0.40),  # suggested 4, gap 2 -> update
        row(3, 10, 0.40),  # suggested 4, gap 1 -> nothing
        row(1, 9, 0.10),  # 9 answers -> nothing
    ]
    updates = cal.difficulty_updates(rows)
    assert [(u.current, u.suggested) for u in updates] == [(1, 5), (2, 4)]


def test_section_scores_and_summary() -> None:
    answers = _answers()
    answers.append(cal.Answer(ATTEMPTS["A"], uuid4(), "Test 1", 2, 11, "matching", 3, True))
    assert cal.section_scores(answers) == {("Test 1", 1): [1, 1, 2, 3], ("Test 1", 2): [1]}
    summary = cal.summarize([1, 1, 2, 3])
    assert summary == cal.ScoreSummary(n=4, mean=1.75, median=1.5, low=1, high=3)
    assert cal.summarize([]) is None


def test_compare_bands_on_hand_computed_data() -> None:
    attempts = [
        cal.Attempt(uuid4(), USER_A, "Test 1", True, 27, 6.5),  # expected 6.0: +0.5
        cal.Attempt(uuid4(), USER_B, "Test 1", True, 30, 7.0),  # expected 7.0: 0
        cal.Attempt(uuid4(), USER_C, "Test 1", True, 16, 5.0),  # expected 6.0: -1.0
        cal.Attempt(uuid4(), USER_C, "Test 1", False, 8, None),  # partial: skipped
        cal.Attempt(uuid4(), USER_D, "Test 1", True, 5, None),  # no band (raw <= 10): skipped
        cal.Attempt(uuid4(), uuid4(), "Test 1", True, 30, 7.0),  # no expected band: skipped
    ]
    expected = {USER_A: 6.0, USER_B: 7.0, USER_C: 6.0, USER_D: 4.0}
    result = cal.compare_bands(attempts, expected)
    assert result is not None
    assert result.n == 3
    assert result.mean_difference == pytest.approx(-1 / 6)
    assert result.mean_absolute_difference == pytest.approx(0.5)
    assert result.within_half == pytest.approx(2 / 3)
    assert result.within_one == 1.0
    assert (result.higher, result.lower, result.equal) == (1, 1, 1)
    assert result.differences == Counter({0.5: 1, 0.0: 1, -1.0: 1})
    assert cal.compare_bands(attempts[3:5], expected) is None


def test_read_expected() -> None:
    user = uuid4()
    assert cal.read_expected(f"user_id,expected_band\n{user},6.5\n") == {user: 6.5}
    for band in ("6.3", "9.5", "-1"):
        with pytest.raises(ValueError, match="line 2"):
            cal.read_expected(f"user_id,expected_band\n{user},{band}\n")


# --------------------------------------------------------------------------- output


def _attempts(count: int) -> list[Any]:
    users = [USER_A, USER_B, USER_C, USER_D]
    return [
        cal.Attempt(uuid4(), users[i % 4], "Test 1", True, 20 + i % 3, 5.5 + (i % 2) * 0.5)
        for i in range(count)
    ]


def test_report_is_indicative_below_thirty_attempts_and_holds_no_ids() -> None:
    attempts = _attempts(4)
    report = cal.render_report(attempts, _answers(), {USER_A: 6.0}, cohort=True)
    assert "**Indicative only.**" in report and "No data yet" not in report
    assert "beta cohort only" in report
    assert (
        "| Test 1 | 3 | `form_completion` | 4 | 0.50 | -0.30 | negative_discrimination |" in report
    )
    assert "| Test 1 | 1 | 4 | 1.8 | 1.5 | 1-3 | 1: 2, 2: 1, 3: 1 |" in report
    assert "- Compared attempts: 1" in report
    assert "not an official IELTS calibration" in report
    for private in [
        *map(str, (USER_A, USER_B, USER_C, USER_D, Q1, Q2, Q3)),
        *map(str, ATTEMPTS.values()),
    ]:
        assert private not in report
    assert "Indicative only" not in cal.render_report(_attempts(30), [], None, cohort=False)


def test_report_without_data() -> None:
    report = cal.render_report([], [], None, cohort=False)
    assert "- Submitted attempts: 0 (0 full tests, 0 partial)" in report
    assert "**No data yet.**" in report and "Indicative only" not in report
    assert "No question is flagged." in report
    assert "No difficulty change is suggested." in report
    assert "No section has answers yet." in report
    assert "No full-test attempt yet." in report
    assert "No expected-band CSV was given" in report


def test_patch_files() -> None:
    update = cal.DifficultyUpdate(Q1, "Test 1", 7, 2, 5, 0.2, 12)
    assert cal.patch_csv([update]) == (
        f"question_id,test,number,current,suggested,p,answers\n{Q1},Test 1,7,2,5,0.20,12\n"
    )
    sql = cal.patch_sql([update])
    assert sql.startswith("-- Calibration v0") and "BEGIN;" in sql and sql.endswith("COMMIT;\n")
    assert (
        f"UPDATE questions SET difficulty=5, updated_at=now() WHERE id='{Q1}' AND difficulty=2;"
        in sql
    )


def test_main_writes_the_report_and_the_patch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = [(attempt, USER_A, "Test 1", True, 22, 6.0) for attempt in ATTEMPTS.values()]
    answer_rows = [
        (
            a.attempt_id,
            a.question_id,
            a.test_title,
            a.section_no,
            a.number,
            a.question_type,
            1,
            a.correct,
        )
        for a in _answers()
    ]

    class FakeCursor:
        def __enter__(self) -> "FakeCursor":
            return self

        def __exit__(self, *exc: object) -> None:
            return None

        def execute(self, query: str, params: object) -> None:
            self.rows = rows if query == cal.ATTEMPTS_QUERY else answer_rows

        def fetchall(self) -> list[tuple[Any, ...]]:
            return list(self.rows)

    class FakeConnection(FakeCursor):
        read_only = False

        def cursor(self) -> FakeCursor:
            return FakeCursor()

    monkeypatch.setenv("DATABASE_URL", "postgresql://unused")
    monkeypatch.setattr(psycopg, "connect", lambda url: FakeConnection())
    report, patches = tmp_path / "report.md", tmp_path / "patch"
    cal.main(["--report", str(report), "--patch-dir", str(patches)])
    assert "## Questions to review" in report.read_text()
    assert "Indicative only" in report.read_text()
    assert (patches / "difficulty-patch.csv").read_text().startswith("question_id,")
    assert "BEGIN;" in (patches / "difficulty-patch.sql").read_text()


@pytest.mark.skipif("DATABASE_URL" not in os.environ, reason="needs PostgreSQL")
def test_load_reads_only_submitted_attempts_of_the_cohort() -> None:
    schema = "calibrate_" + uuid4().hex
    test, section, group = uuid4(), uuid4(), uuid4()
    member, outsider = uuid4(), uuid4()
    submitted, in_progress, other = uuid4(), uuid4(), uuid4()
    question = uuid4()
    with psycopg.connect(os.environ["DATABASE_URL"]) as connection:
        try:
            with connection.cursor() as db:
                db.execute(f"CREATE SCHEMA {schema}")
                db.execute(f"SET LOCAL search_path TO {schema}")
                db.execute(
                    "CREATE TABLE tests(id uuid, title text);"
                    "CREATE TABLE sections(id uuid, section_no int);"
                    "CREATE TABLE question_groups(id uuid, section_id uuid, type text);"
                    "CREATE TABLE questions(id uuid, group_id uuid, number int, difficulty int);"
                    "CREATE TABLE attempts(id uuid, user_id uuid, test_id uuid, section_nos int[],"
                    " status text, raw_score int, band_estimate numeric);"
                    "CREATE TABLE answers(attempt_id uuid, question_id uuid, is_correct boolean)"
                )
                db.execute("INSERT INTO tests VALUES (%s,'Test 1')", (test,))
                db.execute("INSERT INTO sections VALUES (%s,2)", (section,))
                db.execute(
                    "INSERT INTO question_groups VALUES (%s,%s,'matching')", (group, section)
                )
                db.execute("INSERT INTO questions VALUES (%s,%s,14,4)", (question, group))
                for attempt, user, status, sections in (
                    (submitted, member, "submitted", [1, 2, 3, 4]),
                    (in_progress, member, "in_progress", [2]),
                    (other, outsider, "submitted", [2]),
                ):
                    db.execute(
                        "INSERT INTO attempts VALUES (%s,%s,%s,%s,%s,31,7.0)",
                        (attempt, user, test, sections, status),
                    )
                    db.execute("INSERT INTO answers VALUES (%s,%s,NULL)", (attempt, question))
                attempts, answers = cal.load(db, [member])
                assert attempts == [cal.Attempt(submitted, member, "Test 1", True, 31, 7.0)]
                assert answers == [
                    cal.Answer(submitted, question, "Test 1", 2, 14, "matching", 4, False)
                ]
                everyone, _ = cal.load(db, None)
                assert {item.attempt_id for item in everyone} == {submitted, other}
                assert {item.full for item in everyone} == {True, False}

                # A second version with the same title is a separate test in the report.
                version2 = uuid4()
                db.execute("INSERT INTO tests VALUES (%s,'Test 1')", (version2,))
                db.execute("UPDATE attempts SET test_id=%s WHERE id=%s", (version2, other))
                everyone, rows = cal.load(db, None)
                labels = {
                    submitted: f"Test 1 ({str(test)[:8]})",
                    other: f"Test 1 ({str(version2)[:8]})",
                }
                assert {item.attempt_id: item.test_title for item in everyone} == labels
                assert {row.attempt_id: row.test_title for row in rows} == labels
                assert len(cal.section_scores(rows)) == 2
        finally:
            connection.rollback()


def test_the_committed_report_is_generated() -> None:
    """docs/reports/calibration-v0.md comes from the script, not from hand edits."""
    text = Path("docs/reports/calibration-v0.md").read_text()
    assert text.startswith("# Calibration v0 (Listening)\n")
    assert "Generated by `apps/pipeline/scripts/calibrate.py`" in text
