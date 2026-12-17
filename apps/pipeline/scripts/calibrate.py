"""Calibration v0 (L-48): flag miscalibrated questions and check how the band estimate behaves.

Reads submitted attempts (optionally only a beta cohort) and writes a Markdown report plus a
difficulty patch (CSV and SQL) for humans to review. It changes nothing in the database and
never touches the band table. With fewer than 30 attempts the results are indicative only.

Usage:
  DATABASE_URL=... python apps/pipeline/scripts/calibrate.py \
      [--cohort cohort.txt] [--expected expected.csv] \
      [--report docs/reports/calibration-v0.md] [--patch-dir var/calibration]

``cohort.txt``: one learner id per line (as for export_beta_stats.py).
``expected.csv``: columns ``user_id,expected_band``, the band each learner expected.
The report holds aggregates only: no learner id, no question text, no answer.
"""

import argparse
import csv
import io
import os
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from math import sqrt
from pathlib import Path
from statistics import fmean, median
from typing import Any, Protocol
from uuid import UUID

MIN_RELIABLE_ATTEMPTS = 30  # below this the whole report is indicative only
TOO_HARD = 0.15  # flag a question when fewer than 15 % answer it right
TOO_EASY = 0.95  # or more than 95 %
MIN_ANSWERS_FOR_DIFFICULTY = 10  # no difficulty suggestion from fewer answers
MIN_DIFFICULTY_GAP = 2  # suggest a change only when it is 2+ steps from the current tag
# v0 mapping from the share of right answers to the R-GEN-12 scale (1 easy .. 5 hard):
# p >= .85 -> 1, >= .70 -> 2, >= .50 -> 3, >= .30 -> 4, else 5.
DIFFICULTY_CUTS = ((0.85, 1), (0.70, 2), (0.50, 3), (0.30, 4))

DEFAULT_REPORT = Path("docs/reports/calibration-v0.md")
DEFAULT_PATCH_DIR = Path("var/calibration")


# --------------------------------------------------------------------------- data


@dataclass(frozen=True)
class Answer:
    attempt_id: UUID
    question_id: UUID
    test_title: str  # unique label, see _LABELLED_TESTS
    section_no: int
    number: int
    question_type: str
    difficulty: int
    correct: bool


@dataclass(frozen=True)
class Attempt:
    attempt_id: UUID
    user_id: UUID
    test_title: str  # unique label, see _LABELLED_TESTS
    full: bool  # all four sections: raw score and band estimate apply to the whole test
    raw_score: int
    band_estimate: float | None


class Cursor(Protocol):
    def execute(self, query: str, params: Mapping[str, object]) -> object: ...
    def fetchall(self) -> list[tuple[Any, ...]]: ...


# Titles are not unique (a new version of a published test may keep its title, §5), and the
# report groups by this label: a shared title gets the start of the test id.
_LABELLED_TESTS = """(SELECT id, CASE WHEN count(*) OVER (PARTITION BY title) > 1
  THEN title || ' (' || left(id::text, 8) || ')' ELSE title END AS title FROM tests)"""

ATTEMPTS_QUERY = f"""
SELECT a.id, a.user_id, t.title, cardinality(a.section_nos)=4, coalesce(a.raw_score,0),
  a.band_estimate
FROM attempts a JOIN {_LABELLED_TESTS} t ON t.id=a.test_id
WHERE a.status='submitted' AND (%(cohort)s::uuid[] IS NULL OR a.user_id=ANY(%(cohort)s::uuid[]))
ORDER BY t.title, a.id
"""

ANSWERS_QUERY = f"""
SELECT a.id, q.id, t.title, s.section_no, q.number, g.type, q.difficulty,
  coalesce(r.is_correct,false)
FROM attempts a JOIN {_LABELLED_TESTS} t ON t.id=a.test_id JOIN answers r ON r.attempt_id=a.id
JOIN questions q ON q.id=r.question_id JOIN question_groups g ON g.id=q.group_id
JOIN sections s ON s.id=g.section_id
WHERE a.status='submitted' AND (%(cohort)s::uuid[] IS NULL OR a.user_id=ANY(%(cohort)s::uuid[]))
ORDER BY t.title, q.number, a.id
"""


def load(db: Cursor, cohort: Sequence[UUID] | None) -> tuple[list[Attempt], list[Answer]]:
    params = {"cohort": None if cohort is None else [str(user) for user in cohort]}
    db.execute(ATTEMPTS_QUERY, params)
    attempts = [
        Attempt(
            UUID(str(row[0])), UUID(str(row[1])), row[2], bool(row[3]), int(row[4]), _band(row[5])
        )
        for row in db.fetchall()
    ]
    db.execute(ANSWERS_QUERY, params)
    answers = [
        Answer(
            UUID(str(row[0])),
            UUID(str(row[1])),
            row[2],
            int(row[3]),
            int(row[4]),
            str(row[5]),
            int(row[6]),
            bool(row[7]),
        )
        for row in db.fetchall()
    ]
    return attempts, answers


def _band(value: object) -> float | None:
    return None if value is None else float(str(value))


# --------------------------------------------------------------------------- statistics


def point_biserial(item: Sequence[int], rest: Sequence[float]) -> float | None:
    """Pearson correlation of a 0/1 item with the rest score. None when either side has no
    variance (everyone right, everyone wrong, or all rest scores equal) or n < 2."""
    n = len(item)
    if n != len(rest):
        raise ValueError("item and rest must have the same length")
    if n < 2:
        return None
    mean_x, mean_y = fmean(item), fmean(rest)
    cov = sum((x - mean_x) * (y - mean_y) for x, y in zip(item, rest, strict=True))
    var_x = sum((x - mean_x) ** 2 for x in item)
    var_y = sum((y - mean_y) ** 2 for y in rest)
    if var_x == 0 or var_y == 0:
        return None
    return cov / sqrt(var_x * var_y)


@dataclass(frozen=True)
class QuestionStats:
    question_id: UUID
    test_title: str  # unique label, see _LABELLED_TESTS
    number: int
    question_type: str
    difficulty: int
    n: int
    p: float  # share of right answers ("p-value" in item analysis)
    discrimination: float | None  # point-biserial with the rest of the attempt's score

    @property
    def flags(self) -> tuple[str, ...]:
        return flags_for(self.p, self.discrimination)


def flags_for(p: float, discrimination: float | None) -> tuple[str, ...]:
    found = []
    if p < TOO_HARD:
        found.append("too_hard")
    if p > TOO_EASY:
        found.append("too_easy")
    if discrimination is not None and discrimination < 0:
        found.append("negative_discrimination")
    return tuple(found)


def question_stats(answers: Sequence[Answer]) -> list[QuestionStats]:
    """One row per question, in test and question order. The rest score of an answer is the
    attempt's other right answers, so the item does not correlate with itself."""
    totals: Counter[UUID] = Counter()
    for answer in answers:
        totals[answer.attempt_id] += answer.correct
    by_question: dict[UUID, list[Answer]] = defaultdict(list)
    for answer in answers:
        by_question[answer.question_id].append(answer)
    rows = []
    for question_id, group in by_question.items():
        first = group[0]
        item = [int(answer.correct) for answer in group]
        rest = [totals[answer.attempt_id] - int(answer.correct) for answer in group]
        rows.append(
            QuestionStats(
                question_id,
                first.test_title,
                first.number,
                first.question_type,
                first.difficulty,
                len(group),
                fmean(item),
                point_biserial(item, rest),
            )
        )
    return sorted(rows, key=lambda row: (row.test_title, row.number, str(row.question_id)))


def suggested_difficulty(p: float) -> int:
    for cut, difficulty in DIFFICULTY_CUTS:
        if p >= cut:
            return difficulty
    return 5


@dataclass(frozen=True)
class DifficultyUpdate:
    question_id: UUID
    test_title: str  # unique label, see _LABELLED_TESTS
    number: int
    current: int
    suggested: int
    p: float
    n: int


def difficulty_updates(stats: Iterable[QuestionStats]) -> list[DifficultyUpdate]:
    updates = []
    for row in stats:
        suggested = suggested_difficulty(row.p)
        if (
            row.n >= MIN_ANSWERS_FOR_DIFFICULTY
            and abs(suggested - row.difficulty) >= MIN_DIFFICULTY_GAP
        ):
            updates.append(
                DifficultyUpdate(
                    row.question_id,
                    row.test_title,
                    row.number,
                    row.difficulty,
                    suggested,
                    row.p,
                    row.n,
                )
            )
    return updates


@dataclass(frozen=True)
class ScoreSummary:
    n: int
    mean: float
    median: float
    low: float
    high: float


def summarize(scores: Sequence[float]) -> ScoreSummary | None:
    if not scores:
        return None
    return ScoreSummary(len(scores), fmean(scores), median(scores), min(scores), max(scores))


def section_scores(answers: Iterable[Answer]) -> dict[tuple[str, int], list[int]]:
    """Right answers per attempt and section, by (test title, section number)."""
    per_attempt: Counter[tuple[str, int, UUID]] = Counter()
    for answer in answers:
        per_attempt[(answer.test_title, answer.section_no, answer.attempt_id)] += answer.correct
    scores: dict[tuple[str, int], list[int]] = defaultdict(list)
    for (title, section_no, _), score in per_attempt.items():
        scores[(title, section_no)].append(score)
    return {key: sorted(values) for key, values in sorted(scores.items())}


@dataclass(frozen=True)
class BandComparison:
    n: int
    mean_difference: float  # estimated minus expected: > 0 means the estimate is higher
    mean_absolute_difference: float
    within_half: float  # share of attempts within 0.5 band
    within_one: float
    higher: int
    lower: int
    equal: int
    differences: Counter[float]


def compare_bands(
    attempts: Iterable[Attempt], expected: Mapping[UUID, float]
) -> BandComparison | None:
    """Every submitted full test with a band estimate, against its learner's expected band."""
    diffs = [
        attempt.band_estimate - expected[attempt.user_id]
        for attempt in attempts
        if attempt.full and attempt.band_estimate is not None and attempt.user_id in expected
    ]
    if not diffs:
        return None
    return BandComparison(
        n=len(diffs),
        mean_difference=fmean(diffs),
        mean_absolute_difference=fmean(abs(d) for d in diffs),
        within_half=fmean(abs(d) <= 0.5 for d in diffs),
        within_one=fmean(abs(d) <= 1.0 for d in diffs),
        higher=sum(d > 0 for d in diffs),
        lower=sum(d < 0 for d in diffs),
        equal=sum(d == 0 for d in diffs),
        differences=Counter(diffs),
    )


def read_expected(text: str) -> dict[UUID, float]:
    """``user_id,expected_band`` rows; bands 0..9 in steps of 0.5."""
    expected = {}
    for line, row in enumerate(csv.DictReader(io.StringIO(text)), start=2):
        band = float(row["expected_band"])
        if not 0 <= band <= 9 or band * 2 != int(band * 2):
            raise ValueError(f"line {line}: expected_band must be 0..9 in steps of 0.5")
        expected[UUID(row["user_id"].strip())] = band
    return expected


# --------------------------------------------------------------------------- output


def _num(value: float | None, digits: int = 2) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def _pct(value: float) -> str:
    return f"{value * 100:.0f}%"


def render_report(
    attempts: Sequence[Attempt],
    answers: Sequence[Answer],
    expected: Mapping[UUID, float] | None,
    *,
    cohort: bool,
) -> str:
    stats = question_stats(answers)
    flagged = [row for row in stats if row.flags]
    updates = difficulty_updates(stats)
    full = [attempt for attempt in attempts if attempt.full]
    lines = [
        "# Calibration v0 (Listening)",
        "",
        "> Generated by `apps/pipeline/scripts/calibrate.py` (L-48). Classical item analysis on "
        "our own learners' answers: **not an official IELTS calibration**. Nothing in the "
        "database or the band table is changed; the difficulty patch is for humans to review.",
        "",
        "## Sample",
        "",
        f"- Learners: {'beta cohort only' if cohort else 'all learners'}",
        f"- Submitted attempts: {len(attempts)} ({len(full)} full tests, "
        f"{len(attempts) - len(full)} partial)",
        f"- Learners with an attempt: {len({attempt.user_id for attempt in attempts})}",
        f"- Questions with answers: {len(stats)}",
        "",
    ]
    if not attempts:
        lines += [
            "> **No data yet.** There is no submitted attempt to analyse, so nothing below is a "
            "finding. Run the script on the beta database (with `--cohort`) after the beta.",
            "",
        ]
    elif len(attempts) < MIN_RELIABLE_ATTEMPTS:
        lines += [
            f"> **Indicative only.** Fewer than {MIN_RELIABLE_ATTEMPTS} submitted attempts. "
            "A p-value or a discrimination from a few answers can change a lot with one more "
            "learner: read every number below as a hint, not a measurement.",
            "",
        ]
    lines += [
        "## Questions to review",
        "",
        f"Flagged when fewer than {_pct(TOO_HARD)} answer right (`too_hard`), more than "
        f"{_pct(TOO_EASY)} (`too_easy`), or the discrimination is negative "
        "(`negative_discrimination`: learners who did better on the rest of the attempt got "
        "this one wrong more often, so the key or a distractor may be off). Discrimination is "
        "the point-biserial correlation with the rest of the attempt's score.",
        "",
    ]
    if flagged:
        lines += [
            "| Test | Q | Type | Answers | p | Discrimination | Flags |",
            "|---|---:|---|---:|---:|---:|---|",
            *(
                f"| {row.test_title} | {row.number} | `{row.question_type}` | {row.n} | "
                f"{_num(row.p)} | {_num(row.discrimination)} | {', '.join(row.flags)} |"
                for row in flagged
            ),
        ]
    else:
        lines.append("No question is flagged.")
    lines += [
        "",
        "## Difficulty tag suggestions",
        "",
        "The R-GEN-12 tag (1 easy .. 5 hard) is set when a question is written. v0 compares it "
        "with the share of right answers (p >= .85: 1, >= .70: 2, >= .50: 3, >= .30: 4, else 5) "
        f"and suggests a change only with at least {MIN_ANSWERS_FOR_DIFFICULTY} answers and a gap "
        f"of {MIN_DIFFICULTY_GAP}+ steps. The same rows are in `difficulty-patch.csv` and "
        "`difficulty-patch.sql` (`--patch-dir`).",
        "",
    ]
    if updates:
        lines += [
            "| Test | Q | Current | Suggested | p | Answers |",
            "|---|---:|---:|---:|---:|---:|",
            *(
                f"| {row.test_title} | {row.number} | {row.current} | {row.suggested} | "
                f"{_num(row.p)} | {row.n} |"
                for row in updates
            ),
        ]
    else:
        lines.append("No difficulty change is suggested.")
    lines += ["", "## Sections", "", "Right answers per attempt in each section (0..10).", ""]
    sections = section_scores(answers)
    if sections:
        lines += [
            "| Test | Section | Attempts | Mean | Median | Min-max | Distribution (score: count) |",
            "|---|---:|---:|---:|---:|---|---|",
        ]
        for (title, section_no), scores in sections.items():
            summary = summarize(scores)
            assert summary is not None
            spread = ", ".join(
                f"{score}: {count}" for score, count in sorted(Counter(scores).items())
            )
            lines.append(
                f"| {title} | {section_no} | {summary.n} | {_num(summary.mean, 1)} | "
                f"{_num(summary.median, 1)} | {summary.low:.0f}-{summary.high:.0f} | {spread} |"
            )
    else:
        lines.append("No section has answers yet.")
    lines += [
        "",
        "## Full tests",
        "",
        "Raw score (0..40) and band estimate of full-test attempts.",
        "",
    ]
    by_test: dict[str, list[Attempt]] = defaultdict(list)
    for attempt in full:
        by_test[attempt.test_title].append(attempt)
    if by_test:
        lines += [
            "| Test | Attempts | Mean raw | Median raw | Min-max | Mean band "
            "| Bands (band: count) |",
            "|---|---:|---:|---:|---|---:|---|",
        ]
        for title, group in sorted(by_test.items()):
            summary = summarize([attempt.raw_score for attempt in group])
            assert summary is not None
            bands = [
                attempt.band_estimate for attempt in group if attempt.band_estimate is not None
            ]
            spread = ", ".join(
                f"{band:g}: {count}" for band, count in sorted(Counter(bands).items())
            )
            mean_band = _num(fmean(bands) if bands else None, 1)
            lines.append(
                f"| {title} | {summary.n} | {_num(summary.mean, 1)} | {_num(summary.median, 1)} | "
                f"{summary.low:.0f}-{summary.high:.0f} | {mean_band} | {spread or 'n/a'} |"
            )
    else:
        lines.append("No full-test attempt yet.")
    lines += ["", "## Band estimate against the expected band", ""]
    comparison = None if expected is None else compare_bands(attempts, expected)
    if expected is None:
        lines.append("No expected-band CSV was given (`--expected`).")
    elif comparison is None:
        lines.append("No full-test attempt with a band estimate matches the expected-band CSV.")
    else:
        lines += [
            "Difference = band estimate minus the band the learner expected.",
            "",
            f"- Compared attempts: {comparison.n}",
            f"- Mean difference: {comparison.mean_difference:+.2f} "
            f"(estimate higher: {comparison.higher}, lower: {comparison.lower}, "
            f"equal: {comparison.equal})",
            f"- Mean absolute difference: {comparison.mean_absolute_difference:.2f}",
            f"- Within 0.5 band: {_pct(comparison.within_half)}; within 1 band: "
            f"{_pct(comparison.within_one)}",
            "- Differences (difference: count): "
            + ", ".join(
                f"{diff:+g}: {count}" for diff, count in sorted(comparison.differences.items())
            ),
        ]
    lines += [
        "",
        "## Notes",
        "",
        "- Self-reported expected bands are guesses too: a steady gap in one direction is worth "
        "a look, single differences are not.",
        "- The band table (`apps/api/app/services/band_table.json`) is never changed by this "
        "script. A change needs a reviewed `contract-change` PR.",
        "- MASTER_CONTEXT §5: questions of a published test are immutable. Applying the "
        "difficulty patch to a published test is a PM decision.",
        "",
    ]
    return "\n".join(lines)


def patch_csv(updates: Iterable[DifficultyUpdate]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(("question_id", "test", "number", "current", "suggested", "p", "answers"))
    for row in updates:
        writer.writerow(
            (
                row.question_id,
                row.test_title,
                row.number,
                row.current,
                row.suggested,
                f"{row.p:.2f}",
                row.n,
            )
        )
    return out.getvalue()


def patch_sql(updates: Iterable[DifficultyUpdate]) -> str:
    lines = [
        "-- Calibration v0 difficulty suggestions (apps/pipeline/scripts/calibrate.py).",
        "-- Review every line before applying. MASTER_CONTEXT §5: questions of a published",
        "-- test are immutable; the PM decides whether these internal tags may change.",
        "-- Each update applies only if the tag is still the one the suggestion was made from.",
        "BEGIN;",
    ]
    lines += [
        f"UPDATE questions SET difficulty={row.suggested}, updated_at=now() "
        f"WHERE id='{row.question_id}' AND difficulty={row.current};  -- p={row.p:.2f} n={row.n}"
        for row in updates
    ]
    lines += ["COMMIT;", ""]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> None:
    import psycopg

    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--cohort", type=Path, help="learner ids, one per line")
    parser.add_argument("--expected", type=Path, help="CSV: user_id,expected_band")
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--patch-dir", type=Path, default=DEFAULT_PATCH_DIR)
    args = parser.parse_args(argv)
    cohort = None
    if args.cohort is not None:
        cohort = [
            UUID(line.strip()) for line in args.cohort.read_text().splitlines() if line.strip()
        ]
    expected = None if args.expected is None else read_expected(args.expected.read_text())
    with psycopg.connect(os.environ["DATABASE_URL"]) as connection:
        connection.read_only = True
        with connection.cursor() as cursor:
            attempts, answers = load(cursor, cohort)
    stats = question_stats(answers)
    updates = difficulty_updates(stats)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(render_report(attempts, answers, expected, cohort=cohort is not None))
    args.patch_dir.mkdir(parents=True, exist_ok=True)
    (args.patch_dir / "difficulty-patch.csv").write_text(patch_csv(updates))
    (args.patch_dir / "difficulty-patch.sql").write_text(patch_sql(updates))
    print(
        f"{len(attempts)} attempts, {len(stats)} questions, "
        f"{sum(bool(row.flags) for row in stats)} flagged, "
        f"{len(updates)} difficulty suggestions -> {args.report}, {args.patch_dir}"
    )


if __name__ == "__main__":
    main()
