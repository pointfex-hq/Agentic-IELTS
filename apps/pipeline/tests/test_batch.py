import json
import random
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

import cli
import pytest
from alembic import command
from alembic.config import Config
from batch import (
    BatchReport,
    BatchResult,
    BatchSlot,
    Job,
    JobOutcome,
    RunInfo,
    SlotReport,
    build_report,
    fake_graph_factory,
    fake_nodes,
    fake_script,
    history_reader,
    plan_batch,
    plan_jobs,
    render_report,
    run_batch,
    run_jobs,
    summary_lines,
)
from graphs.generation import GenerationState, NodeHandler
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy import Connection, Engine, select
from sqlalchemy.orm import Session
from validation.rules import RejectCode

from listening_core.db.models import ListeningTest, Question
from listening_core.db.session import database_engine
from listening_core.llm.budget import BudgetExceededError
from listening_core.llm.client import ProviderLimitError

if TYPE_CHECKING:
    import plan_section as plan_module
    from check_script import check_script
    from plan_section import SeedTopic, section_blueprint, target_duration_s
    from validate_solver import SectionValidation, ValidationMetrics
else:
    import nodes.plan_section as plan_module
    from nodes.check_script import check_script
    from nodes.plan_section import SeedTopic, section_blueprint, target_duration_s
    from nodes.validate_solver import SectionValidation, ValidationMetrics


# ---------------------------------------------------------------- topics and plan


def _library(n_per_section: int, tag: str = "") -> list[SeedTopic]:
    accents = ["british", "australian", "north_american", "new_zealand"]
    return [
        SeedTopic(f"{tag}topic {section}-{k}", section, accents[(section + k) % 4])
        for k in range(n_per_section)
        for section in (1, 2, 3, 4)
    ]


def test_seed_topics_cover_five_tests_with_room_to_spare() -> None:
    entries, accents = plan_module.topic_library()

    assert len(entries) >= 20
    assert Counter(entry.section_no for entry in entries).most_common()[-1][1] >= 5
    assert {entry.accent_profile for entry in entries} == set(accents)


def test_seed_plan_gives_five_tests_distinct_topics_and_an_accent_mix() -> None:
    slots = plan_batch(5)

    assert len(slots) == 20
    assert len({slot.topic.casefold() for slot in slots}) == 20
    for test_no in range(1, 6):
        row = [slot for slot in slots if slot.test_no == test_no]
        assert [slot.section_no for slot in row] == [1, 2, 3, 4]
        assert len({slot.accent_profile for slot in row}) >= 2  # R-STR-15


def test_plan_is_stable_and_fake_topics_never_match_real_ones() -> None:
    real, fake = plan_batch(2), plan_batch(2, fake=True)

    assert plan_batch(2) == real
    assert [slot.topic for slot in fake] == ["[fake] " + slot.topic for slot in real]


def test_plan_rejects_a_topic_used_twice() -> None:
    library = _library(2)
    library[4] = SeedTopic("TOPIC 1-0", 1, "australian")  # same as "topic 1-0", other case

    with pytest.raises(ValueError, match="used twice"):
        plan_batch(2, library=library)


def test_plan_needs_enough_topics_and_two_accents_per_test() -> None:
    with pytest.raises(ValueError, match="at least 3 topics"):
        plan_batch(3, library=_library(2))
    one_accent = [SeedTopic(f"topic {no}", no, "british") for no in (1, 2, 3, 4)]
    with pytest.raises(ValueError, match="R-STR-15"):
        plan_batch(1, library=one_accent)


def test_planning_a_seed_topic_uses_its_tagged_accent() -> None:
    entries, _ = plan_module.topic_library()
    tags = {entry.topic: entry.accent_profile for entry in entries}
    for seed in range(8):
        planned = plan_module.plan_section(GenerationState(section_no=2), rng=random.Random(seed))
        assert planned.accent_profile == tags[planned.topic]
    first = entries[0]
    given = GenerationState(section_no=first.section_no, topic=f" {first.topic.upper()} ")
    assert plan_module.plan_section(given).accent_profile == first.accent_profile


def test_topic_file_rejects_duplicates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    topics = tmp_path / "topics.yaml"
    entries = [
        {"section": 1, "accent_profile": "british", "topic": "Booking a cottage"},
        {"section": 2, "accent_profile": "british", "topic": "  booking  A cottage "},
    ]
    topics.write_text(json.dumps({"accent_profiles": ["british"], "topics": entries}))
    monkeypatch.setattr(plan_module, "_TOPICS_FILE", topics)

    with pytest.raises(ValueError, match="more than once"):
        plan_module.topic_library()


# ---------------------------------------------------------------- jobs


def _slot(section_no: int = 1, test_no: int = 1) -> BatchSlot:
    return BatchSlot(test_no, section_no, f"topic {test_no}-{section_no}", "british")


def _run(status: str, *, saved: bool = False, cost: str = "0", retries: int = 0) -> RunInfo:
    return RunInfo(uuid4(), status, retries, Decimal(cost), uuid4() if saved else None)


def test_jobs_start_new_slots_resume_unfinished_runs_and_skip_the_rest() -> None:
    slots = [_slot(n) for n in (1, 2, 3, 4)]
    failed, running = _run("failed"), _run("running")
    runs = {
        slots[0].key: [failed],
        slots[1].key: [running],
        slots[2].key: [_run("failed"), _run("validated", saved=True)],  # done earlier
    }
    needs_human = BatchSlot(2, 1, "topic 2-1", "british")
    runs[needs_human.key] = [_run("needs_human")]

    jobs = plan_jobs([*slots, needs_human], runs)

    assert jobs == [
        Job(slots[0], failed.run_id),
        Job(slots[1], running.run_id),
        Job(slots[3], None),
    ]


def test_jobs_never_exceed_the_concurrency_limit() -> None:
    lock = threading.Lock()
    in_flight, peak = 0, 0

    def work(job: Job) -> JobOutcome:
        nonlocal in_flight, peak
        with lock:
            in_flight += 1
            peak = max(peak, in_flight)
        time.sleep(0.03)
        with lock:
            in_flight -= 1
        return JobOutcome(job.slot, "validated")

    outcomes = run_jobs([Job(_slot(1, n), None) for n in range(1, 11)], work, concurrency=3)

    assert [outcome.status for outcome in outcomes] == ["validated"] * 10
    assert peak == 3


def test_jobs_stop_starting_after_the_budget_runs_out() -> None:
    def work(job: Job) -> JobOutcome:
        return JobOutcome(job.slot, "budget" if job.slot.test_no == 2 else "validated")

    outcomes = run_jobs([Job(_slot(1, n), None) for n in range(1, 6)], work, concurrency=1)

    assert [outcome.status for outcome in outcomes] == [
        "validated",
        "budget",
        "skipped",
        "skipped",
        "skipped",
    ]


# ---------------------------------------------------------------- fake content


@pytest.mark.parametrize("section_no", [1, 2, 3, 4])
def test_fake_scripts_pass_the_real_script_checks(section_no: int) -> None:
    groups = section_blueprint(section_no)["groups"]
    assert isinstance(groups, list)

    script = fake_script(section_no, "british", groups)
    report = check_script(
        script, section_no=section_no, target_duration_s=target_duration_s(section_no)
    )

    assert report.passed, report.errors


# ---------------------------------------------------------------- report


def test_report_shows_status_cost_reject_rate_and_retries() -> None:
    metrics = ValidationMetrics(
        questions=10,
        rejected=3,
        reject_rate=0.3,
        by_reason={RejectCode.SOLVER_MISMATCH: 2, RejectCode.EVIDENCE_NOT_FOUND: 1},
        reject_rate_by_reason={RejectCode.SOLVER_MISMATCH: 0.2, RejectCode.EVIDENCE_NOT_FOUND: 0.1},
    )
    rejected = SectionValidation(passed=False, feedback=["x"], metrics=metrics, prompt_version={})
    clean_metrics = ValidationMetrics(
        questions=10, rejected=0, reject_rate=0.0, by_reason={}, reject_rate_by_reason={}
    )
    clean = SectionValidation(passed=True, feedback=[], metrics=clean_metrics, prompt_version={})
    done = _run("validated", saved=True, cost="0.40", retries=1)
    report = BatchReport(
        generated_at=datetime(2026, 12, 16, 9, 30, tzinfo=UTC),
        fake=False,
        budget_stopped=True,
        command="listening-gen batch --tests 1 --concurrency 4",
        sections=[
            SlotReport(_slot(1), (done, _run("failed", cost="0.10")), (rejected, clean)),
            SlotReport(_slot(2), (_run("needs_human", cost="0.25", retries=2),), ()),
            SlotReport(_slot(3), (), ()),
            SlotReport(_slot(4), (), ()),
        ],
        tests={},
    )

    markdown = render_report(report)

    assert "Fake dry run" not in markdown
    assert "| Sections validated | 1 / 4 |" in markdown
    assert "| Total LLM cost (USD) | 0.7500 |" in markdown
    assert "| Average retries per run | 1.00 |" in markdown
    assert "| Questions rejected | 3 (15.0%) |" in markdown
    assert "| Stopped by an LLM budget or limit | yes |" in markdown
    assert "| `solver_mismatch` | 2 | 10.0% |" in markdown
    assert "| `evidence_not_found` | 1 | 5.0% |" in markdown
    assert "| needs_human | 1 |" in markdown and "| not started | 2 |" in markdown
    assert "| 1 | Listening Test 1 | not assembled yet |" in markdown
    assert summary_lines(report)[-1].startswith("tests assembled 0/1 | sections validated 1/4")


# ---------------------------------------------------------------- batch against PostgreSQL


@pytest.fixture
def connection() -> Iterator[Connection]:
    command.upgrade(Config("apps/api/alembic.ini"), "head")
    engine = database_engine()
    with engine.connect() as connection:
        outer = connection.begin()
        try:
            yield connection
        finally:
            outer.rollback()
    engine.dispose()


@pytest.fixture
def engine() -> Iterator[Engine]:
    engine = database_engine()
    yield engine
    engine.dispose()


def _sessions(connection: Connection) -> Callable[[], Session]:
    # Commits release a savepoint; the fixture rolls everything back. Concurrency 1 keeps
    # the one shared connection to a single thread at a time.
    return partial(Session, bind=connection, join_transaction_mode="create_savepoint")


class _Calls:
    def __init__(self) -> None:
        self.counts: Counter[tuple[str, int]] = Counter()
        self.lock = threading.Lock()

    def wrap(self, name: str, node: NodeHandler) -> NodeHandler:
        def counted(state: GenerationState) -> GenerationState:
            with self.lock:
                self.counts[(name, state.section_no)] += 1
            return node(state)

        return counted


def _batch(
    connection: Connection,
    engine: Engine,
    checkpointer: MemorySaver,
    slots: list[BatchSlot],
    overrides: dict[str, NodeHandler],
) -> tuple[Callable[[], Session], BatchResult]:
    sessions = _sessions(connection)
    result = run_batch(
        slots,
        graph_factory=fake_graph_factory(checkpointer, sessions, overrides),
        session_factory=sessions,
        engine=engine,
        concurrency=1,
        fake=True,
    )
    return sessions, result


def _unique_plan() -> list[BatchSlot]:
    return plan_batch(1, fake=True, library=_library(1, tag=f"{uuid4()} "))


def test_batch_resumes_a_crashed_section_and_assembles_the_test_once(
    connection: Connection, engine: Engine
) -> None:
    slots, checkpointer, calls = _unique_plan(), MemorySaver(), _Calls()
    crash = iter([True])

    def flaky_questions(state: GenerationState) -> GenerationState:
        if state.section_no == 3 and next(crash, False):
            raise RuntimeError("worker killed")
        return fake_nodes(_sessions(connection))["generate_questions"](state)

    overrides = {
        "write_script": calls.wrap(
            "write_script", fake_nodes(_sessions(connection))["write_script"]
        ),
        "generate_questions": calls.wrap("generate_questions", flaky_questions),
    }

    _, first = _batch(connection, engine, checkpointer, slots, overrides)
    assert [o.status for o in first.outcomes] == ["validated", "validated", "failed", "validated"]
    assert first.tests == {}

    sessions, second = _batch(connection, engine, checkpointer, slots, overrides)
    assert [o.slot.section_no for o in second.outcomes] == [3]
    assert second.complete
    # Resumed from the checkpoint: the script of section 3 was not written again.
    assert calls.counts[("write_script", 3)] == 1
    assert calls.counts[("generate_questions", 3)] == 2

    _, third = _batch(connection, engine, checkpointer, slots, overrides)
    assert third.outcomes == []
    assert third.tests == second.tests  # found again, not assembled a second time

    test_id = second.tests[1]
    with sessions() as session:
        test = session.get(ListeningTest, test_id)
        assert test is not None and (test.status, test.title) == (
            "draft",
            "[FAKE] Listening Test 1",
        )
        numbers = session.scalars(select(Question.number).where(Question.test_id == test_id))
        assert sorted(numbers) == list(range(1, 41))
    report = build_report(
        second,
        sessions,
        history_reader(checkpointer),
        fake=True,
        command="listening-gen batch --tests 1 --fake",
        now=datetime.now(UTC),
    )
    assert report.status_counts == Counter({"validated": 4})
    assert report.questions_checked == 40
    assert "Fake dry run" in render_report(report)


@pytest.mark.parametrize(
    "error",
    [BudgetExceededError("daily LLM budget used up"), ProviderLimitError("groq HTTP 429", 3600)],
    ids=["budget", "provider-limit"],
)
def test_batch_stops_on_the_budget_and_resumes_the_next_day(
    connection: Connection, engine: Engine, error: Exception
) -> None:
    slots, checkpointer = _unique_plan(), MemorySaver()
    budget_left = iter([True])

    def write_script(state: GenerationState) -> GenerationState:
        if state.section_no == 2 and next(budget_left, False):
            raise error
        return fake_nodes(_sessions(connection))["write_script"](state)

    _, first = _batch(connection, engine, checkpointer, slots, {"write_script": write_script})
    assert [o.status for o in first.outcomes] == ["validated", "budget", "skipped", "skipped"]
    assert first.budget_stopped and not first.complete

    _, second = _batch(connection, engine, checkpointer, slots, {"write_script": write_script})
    assert [o.slot.section_no for o in second.outcomes] == [2, 3, 4]
    assert second.complete


def test_batch_counts_rejections_from_every_validator_attempt(
    connection: Connection, engine: Engine
) -> None:
    slots, checkpointer = _unique_plan(), MemorySaver()
    first_try = iter([True])

    def validate(state: GenerationState) -> GenerationState:
        passed = fake_nodes(_sessions(connection))["validate_solver"](state)
        if state.section_no != 1 or not next(first_try, False):
            return passed
        assert passed.validation is not None
        metrics = passed.validation.metrics.model_copy(
            update={"rejected": 2, "reject_rate": 0.2, "by_reason": {RejectCode.AMBIGUOUS: 2}}
        )
        failed = passed.validation.model_copy(update={"passed": False, "metrics": metrics})
        return passed.model_copy(update={"validation": failed})

    sessions, result = _batch(
        connection, engine, checkpointer, slots, {"validate_solver": validate}
    )
    report = build_report(
        result,
        sessions,
        history_reader(checkpointer),
        fake=True,
        command="listening-gen batch --tests 1 --fake",
        now=datetime.now(UTC),
    )

    assert report.questions_checked == 50  # section 1 was checked twice
    assert report.rejected_by_reason == Counter({"ambiguous": 2})
    assert report.average_retries == pytest.approx(0.25)


# ---------------------------------------------------------------- CLI


def test_cli_refuses_a_real_batch_before_audio_nodes_exist(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def unexpected() -> None:
        raise AssertionError("no database or LLM work may start")

    monkeypatch.setattr(cli, "UNAVAILABLE_NODES", ("synthesize_audio",))
    monkeypatch.setattr(cli, "database_engine", unexpected)

    assert cli.main(["batch", "--tests", "5"]) == 2
    assert "synthesize_audio" in capsys.readouterr().err


def test_cli_rejects_a_plan_the_topics_cannot_fill(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def unexpected() -> None:
        raise AssertionError("no database work may start")

    monkeypatch.setattr(cli, "database_engine", unexpected)

    assert cli.main(["batch", "--tests", "99", "--fake"]) == 2
    assert "at least 99 topics" in capsys.readouterr().err
    for bad in (["--tests", "0"], ["--tests", "1", "--concurrency", "9"]):
        with pytest.raises(SystemExit):
            cli.main(["batch", *bad, "--fake"])
