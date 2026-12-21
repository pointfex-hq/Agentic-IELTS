"""Generate the seed library: N full tests of 4 sections, with resume, cost and a report (L-19).

``listening-gen batch --tests 5 --concurrency 4`` plans one section run per (test, section)
from ``seed/topics.yaml``, runs them through the generation graph (§9) a few at a time,
assembles every test whose four sections are validated, and writes a Markdown report.

A batch can be stopped and run again at any time. Runs are found again by section and topic,
so a validated section is never generated twice, a ``running`` or ``failed`` run is resumed
from its checkpoint, and a test is assembled once (found again by its sections' audio).
"""

import logging
import threading
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from functools import partial
from typing import TYPE_CHECKING, Literal, Protocol, runtime_checkable
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from assemble import assemble_sections
from graphs.generation import (
    CheckpointedGraph,
    GenerationState,
    NodeHandler,
    RunLockedError,
    SessionFactory,
    build_generation_graph,
    resume_generation,
    run_generation,
    run_lock,
)
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import StateSnapshot
from models import PlantedFact, Script, Speaker, Turn
from sqlalchemy import Engine, func, select

from listening_core.db.models import Audio, GenerationRun, ListeningTest, Section
from listening_core.llm.budget import BudgetExceededError
from listening_core.llm.client import ProviderLimitError
from listening_core.schemas.question_bank import (
    Evidence,
    Option,
    Question,
    QuestionGroup,
    QuestionType,
    WordLimit,
    is_text_answer,
)
from listening_core.schemas.transcript import Transcript
from listening_core.transcripts import transcript_from_turns

if TYPE_CHECKING:
    from extract_keys_evidence import KeyedGroup
    from generate_questions import GroupRequest, group_sizes
    from plan_section import SeedTopic, target_duration_s, topic_key, topic_library
    from validate_solver import SectionValidation, ValidationMetrics
else:
    from nodes.extract_keys_evidence import KeyedGroup
    from nodes.generate_questions import GroupRequest, group_sizes
    from nodes.plan_section import SeedTopic, target_duration_s, topic_key, topic_library
    from nodes.validate_solver import SectionValidation, ValidationMetrics

logger = logging.getLogger(__name__)

SECTIONS = (1, 2, 3, 4)
FAKE_TOPIC_PREFIX = "[fake] "
# One batch at a time: two batches would both start runs for the same unfinished slots.
BATCH_LOCK_ID = uuid5(NAMESPACE_URL, "agentic-ielts:listening-gen:batch")
# The checkpoints written right after validate_solver are the ones whose next node is one
# of these (a retry, the save, or needs_human); each holds that attempt's validation.
_AFTER_VALIDATION = frozenset({"generate_questions", "save_to_bank", "needs_human"})

GraphFactory = Callable[[], CheckpointedGraph]
JobStatus = Literal["validated", "needs_human", "failed", "running", "busy", "budget", "skipped"]


# ---------------------------------------------------------------- plan


@dataclass(frozen=True)
class BatchSlot:
    """One section of one test in the batch."""

    test_no: int
    section_no: int
    topic: str
    accent_profile: str

    @property
    def key(self) -> tuple[int, str]:
        return self.section_no, self.topic


def plan_batch(
    n_tests: int, *, fake: bool = False, library: Sequence[SeedTopic] | None = None
) -> list[BatchSlot]:
    """Give test k the k-th topic of each section, in topics.yaml order.

    The plan is the same on every call, which is what lets an interrupted batch find its
    runs again: append new topics to topics.yaml, do not reorder them mid-batch. Fake runs
    get a ``[fake]`` topic prefix so they are never mistaken for real sections.
    """
    if n_tests < 1:
        raise ValueError("--tests must be at least 1")
    entries = list(library) if library is not None else topic_library()[0]
    by_section = {no: [entry for entry in entries if entry.section_no == no] for no in SECTIONS}
    short = [no for no in SECTIONS if len(by_section[no]) < n_tests]
    if short:
        raise ValueError(
            f"topics.yaml needs at least {n_tests} topics for each section; "
            f"section(s) {', '.join(map(str, short))} have fewer"
        )
    slots: list[BatchSlot] = []
    seen: set[str] = set()
    for test_no in range(1, n_tests + 1):
        row = [by_section[no][test_no - 1] for no in SECTIONS]
        if len({entry.accent_profile for entry in row}) < 2:
            raise ValueError(
                f"test {test_no} would use one accent profile only; R-STR-15 needs at least "
                "two, so change an accent_profile in topics.yaml"
            )
        for entry in row:
            if topic_key(entry.topic) in seen:
                raise ValueError(f"the topic {entry.topic!r} would be used twice")
            seen.add(topic_key(entry.topic))
            topic = FAKE_TOPIC_PREFIX + entry.topic if fake else entry.topic
            slots.append(BatchSlot(test_no, entry.section_no, topic, entry.accent_profile))
    return slots


def _tests(slots: Sequence[BatchSlot]) -> dict[int, list[BatchSlot]]:
    tests: dict[int, list[BatchSlot]] = defaultdict(list)
    for slot in slots:
        tests[slot.test_no].append(slot)
    return dict(sorted(tests.items()))


# ---------------------------------------------------------------- existing runs


@dataclass(frozen=True)
class RunInfo:
    run_id: UUID
    status: str
    retries: int
    cost_usd: Decimal
    test_id: UUID | None


def find_runs(
    session_factory: SessionFactory, slots: Sequence[BatchSlot]
) -> dict[tuple[int, str], list[RunInfo]]:
    """Every generation run for each slot's section and topic, newest first."""
    topics = sorted({slot.topic for slot in slots})
    with session_factory() as session:
        rows = session.scalars(
            select(GenerationRun)
            .where(GenerationRun.topic.in_(topics))
            .order_by(GenerationRun.created_at.desc())
        ).all()
        found: dict[tuple[int, str], list[RunInfo]] = defaultdict(list)
        for row in rows:
            found[(row.section_no, row.topic)].append(
                RunInfo(row.id, row.status, row.retries, Decimal(row.cost_usd), row.test_id)
            )
    return dict(found)


def chosen_run(runs: Sequence[RunInfo]) -> RunInfo | None:
    """The slot's validated run if it has one, else its newest run."""
    return next((run for run in runs if _done(run)), runs[0] if runs else None)


def _done(run: RunInfo) -> bool:
    return run.status == "validated" and run.test_id is not None


# ---------------------------------------------------------------- run


@dataclass(frozen=True)
class Job:
    slot: BatchSlot
    resume_run: UUID | None  # None: start a new run


@dataclass(frozen=True)
class JobOutcome:
    slot: BatchSlot
    status: JobStatus
    run_id: UUID | None = None
    error: str | None = None


def plan_jobs(
    slots: Sequence[BatchSlot], runs: Mapping[tuple[int, str], list[RunInfo]]
) -> list[Job]:
    """Start slots without a run, resume ``running``/``failed`` runs, skip the rest.

    A ``needs_human`` run is left for a person (see the runbook): regenerating it blindly
    would pay again for the same failure.
    """
    jobs: list[Job] = []
    for slot in slots:
        run = chosen_run(runs.get(slot.key, []))
        if run is None:
            jobs.append(Job(slot, None))
        elif run.status in {"running", "failed"}:
            jobs.append(Job(slot, run.run_id))
        elif not _done(run):
            logger.warning(
                "batch test=%d section=%d run_id=%s status=%s: left for a person",
                slot.test_no,
                slot.section_no,
                run.run_id,
                run.status,
            )
    return jobs


def run_jobs(
    jobs: Sequence[Job], work: Callable[[Job], JobOutcome], *, concurrency: int
) -> list[JobOutcome]:
    """Run at most ``concurrency`` jobs at a time.

    After a job reports ``budget``, jobs that have not started are skipped; jobs already
    running finish (their runs stay resumable).
    """
    if concurrency < 1:
        raise ValueError("--concurrency must be at least 1")
    stop = threading.Event()

    def guarded(job: Job) -> JobOutcome:
        if stop.is_set():
            return JobOutcome(job.slot, "skipped", job.resume_run)
        outcome = work(job)
        if outcome.status == "budget":
            stop.set()
        return outcome

    with ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="batch") as pool:
        return list(pool.map(guarded, jobs))


def run_slot(
    job: Job, *, graph_factory: GraphFactory, session_factory: SessionFactory, engine: Engine
) -> JobOutcome:
    """Start or resume one section run. A failure is reported, never raised."""
    started: list[UUID] = [job.resume_run] if job.resume_run else []
    slot = job.slot
    try:
        graph = graph_factory()
        if job.resume_run is None:
            initial = GenerationState(
                section_no=slot.section_no, topic=slot.topic, accent_profile=slot.accent_profile
            )
            _, state = run_generation(
                graph, initial, session_factory, engine=engine, on_start=started.append
            )
        else:
            state = resume_generation(graph, job.resume_run, session_factory, engine=engine)
    except (BudgetExceededError, ProviderLimitError) as exc:
        return _outcome(slot, "budget", started, exc)
    except RunLockedError as exc:
        return _outcome(slot, "busy", started, exc)
    except Exception as exc:  # one failed section must not stop the others
        logger.exception("batch test=%d section=%d failed", slot.test_no, slot.section_no)
        return _outcome(slot, "failed", started, exc)
    status: JobStatus = "validated" if state.status == "validated" else "needs_human"
    return _outcome(slot, status, started, None)


def _outcome(
    slot: BatchSlot, status: JobStatus, started: list[UUID], error: Exception | None
) -> JobOutcome:
    run_id = started[0] if started else None
    message = f"{type(error).__name__}: {error}" if error else None
    logger.info(
        "batch test=%d section=%d run_id=%s status=%s%s",
        slot.test_no,
        slot.section_no,
        run_id,
        status,
        f" error={message}" if message else "",
    )
    return JobOutcome(slot, status, run_id, message)


# ---------------------------------------------------------------- assemble


def listening_test_title(test_no: int, *, fake: bool) -> str:
    return f"{'[FAKE] ' if fake else ''}Listening Test {test_no}"


def assemble_ready(
    session_factory: SessionFactory, slots: Sequence[BatchSlot], *, fake: bool
) -> dict[int, UUID]:
    """Assemble each test whose four sections are validated; return test number -> test ID.

    A test that was already assembled from the same four sections is reused, so running
    the batch again never makes a second copy.
    """
    runs = find_runs(session_factory, slots)
    assembled: dict[int, UUID] = {}
    for test_no, test_slots in _tests(slots).items():
        chosen = [chosen_run(runs.get(slot.key, [])) for slot in test_slots]
        saved = [run.test_id for run in chosen if run is not None and _done(run)]
        if len(saved) != len(SECTIONS):
            continue
        with session_factory() as session:
            sections = session.scalars(select(Section).where(Section.test_id.in_(saved))).all()
            section_ids = [section.id for section in sections]
            audio_ids = [section.audio_id for section in sections]
            existing = session.scalars(
                select(Section.test_id)
                .where(Section.audio_id.in_(audio_ids))
                .group_by(Section.test_id)
                .having(func.count(func.distinct(Section.audio_id)) == len(SECTIONS))
                .order_by(Section.test_id)
                .limit(1)
            ).first()
        test_id = existing or assemble_sections(session_factory, section_ids)
        with session_factory() as session, session.begin():
            test = session.get(ListeningTest, test_id)
            if test is not None and test.status == "draft":
                test.title = listening_test_title(test_no, fake=fake)
        assembled[test_no] = test_id
    return assembled


# ---------------------------------------------------------------- batch


@dataclass(frozen=True)
class BatchResult:
    slots: list[BatchSlot]
    outcomes: list[JobOutcome]
    tests: dict[int, UUID]

    @property
    def budget_stopped(self) -> bool:
        return any(outcome.status == "budget" for outcome in self.outcomes)

    @property
    def complete(self) -> bool:
        return len(self.tests) == len(_tests(self.slots))


def run_batch(
    slots: Sequence[BatchSlot],
    *,
    graph_factory: GraphFactory,
    session_factory: SessionFactory,
    engine: Engine,
    concurrency: int,
    fake: bool,
) -> BatchResult:
    """Run every unfinished slot, then assemble the tests that are complete."""
    with ExitStack() as stack:
        try:
            stack.enter_context(run_lock(engine, BATCH_LOCK_ID))
        except RunLockedError:
            raise RunLockedError("another `listening-gen batch` is already running") from None
        jobs = plan_jobs(slots, find_runs(session_factory, slots))
        work = partial(
            run_slot, graph_factory=graph_factory, session_factory=session_factory, engine=engine
        )
        outcomes = run_jobs(jobs, work, concurrency=concurrency)
        tests = assemble_ready(session_factory, slots, fake=fake)
    return BatchResult(list(slots), outcomes, tests)


# ---------------------------------------------------------------- report


@runtime_checkable
class HistoryGraph(Protocol):
    def get_state_history(self, config: RunnableConfig) -> Iterator[StateSnapshot]: ...


def checkpoint_validations(graph: HistoryGraph, run_id: UUID) -> list[SectionValidation]:
    """Every validate_solver result of a run, read back from its checkpoints."""
    config: RunnableConfig = {"configurable": {"thread_id": str(run_id)}}
    found: list[SectionValidation] = []
    for snapshot in graph.get_state_history(config):
        values = snapshot.values
        if not snapshot.next or snapshot.next[0] not in _AFTER_VALIDATION:
            continue
        if isinstance(values, Mapping) and values.get("validation"):
            found.append(SectionValidation.model_validate(values["validation"]))
    return found


def history_reader(
    checkpointer: BaseCheckpointSaver[str],
) -> Callable[[UUID], list[SectionValidation]]:
    graph = build_generation_graph(checkpointer=checkpointer)
    if not isinstance(graph, HistoryGraph):
        raise TypeError("the compiled generation graph cannot list its checkpoints")
    return partial(checkpoint_validations, graph)


@dataclass(frozen=True)
class SlotReport:
    slot: BatchSlot
    runs: tuple[RunInfo, ...]  # newest first
    validations: tuple[SectionValidation, ...]

    @property
    def run(self) -> RunInfo | None:
        return chosen_run(self.runs)

    @property
    def status(self) -> str:
        return self.run.status if self.run else "not started"


@dataclass(frozen=True)
class BatchReport:
    generated_at: datetime
    fake: bool
    budget_stopped: bool
    command: str
    sections: list[SlotReport]
    tests: dict[int, UUID]

    @property
    def n_tests(self) -> int:
        return len({item.slot.test_no for item in self.sections})

    @property
    def status_counts(self) -> Counter[str]:
        return Counter(item.status for item in self.sections)

    @property
    def total_cost(self) -> Decimal:
        return sum((run.cost_usd for item in self.sections for run in item.runs), Decimal("0"))

    @property
    def average_retries(self) -> float:
        retries = [run.retries for item in self.sections for run in item.runs]
        return sum(retries) / len(retries) if retries else 0.0

    @property
    def questions_checked(self) -> int:
        return sum(v.metrics.questions for item in self.sections for v in item.validations)

    @property
    def questions_rejected(self) -> int:
        return sum(v.metrics.rejected for item in self.sections for v in item.validations)

    @property
    def rejected_by_reason(self) -> Counter[str]:
        counts: Counter[str] = Counter()
        for item in self.sections:
            for validation in item.validations:
                counts.update({str(code): n for code, n in validation.metrics.by_reason.items()})
        return counts


def build_report(
    result: BatchResult,
    session_factory: SessionFactory,
    validations: Callable[[UUID], list[SectionValidation]],
    *,
    fake: bool,
    command: str,
    now: datetime,
) -> BatchReport:
    runs = find_runs(session_factory, result.slots)
    sections = []
    for slot in result.slots:
        slot_runs = tuple(runs.get(slot.key, []))
        found = tuple(v for run in slot_runs for v in validations(run.run_id))
        sections.append(SlotReport(slot, slot_runs, found))
    return BatchReport(now, fake, result.budget_stopped, command, sections, result.tests)


def _rate(part: int, whole: int) -> str:
    return f"{part / whole:.1%}" if whole else "0.0%"


def render_report(report: BatchReport) -> str:
    """The Markdown report written to docs/reports/seed-library.md."""
    validated = report.status_counts.get("validated", 0)
    lines = ["# Seed library report", ""]
    if report.fake:
        lines += [
            "> **Fake dry run.** Made with `--fake`: scripted placeholder text, no LLM calls and",
            "> no real audio. Regenerate this report with a real run before handing off to review.",
            "",
        ]
    lines += [
        f"Generated {report.generated_at:%Y-%m-%d %H:%M} UTC by `{report.command}`.",
        "",
        "## Summary",
        "",
        "| Measure | Value |",
        "|---|---|",
        f"| Tests assembled (draft, ready for review) | {len(report.tests)} / {report.n_tests} |",
        f"| Sections validated | {validated} / {len(report.sections)} |",
        f"| Total LLM cost (USD) | {report.total_cost:.4f} |",
        f"| Average retries per run | {report.average_retries:.2f} |",
        f"| Questions checked by the validator | {report.questions_checked} |",
        f"| Questions rejected | {report.questions_rejected} "
        f"({_rate(report.questions_rejected, report.questions_checked)}) |",
        f"| Stopped by an LLM budget or limit | {'yes' if report.budget_stopped else 'no'} |",
        "",
        "## Sections by status",
        "",
        "| Status | Sections |",
        "|---|---|",
        *(f"| {status} | {n} |" for status, n in sorted(report.status_counts.items())),
        "",
        "## Reject rate by reason",
        "",
        "Each validator attempt counts, retries included. The rate is per question checked.",
        "",
    ]
    reasons = report.rejected_by_reason
    if reasons:
        lines += ["| Reason | Questions | Rate |", "|---|---|---|"]
        lines += [
            f"| `{code}` | {n} | {_rate(n, report.questions_checked)} |"
            for code, n in reasons.most_common()
        ]
    else:
        lines.append("No question was rejected.")
    lines += [
        "",
        "## Tests",
        "",
        "| Test | Title | Test ID |",
        "|---|---|---|",
    ]
    for test_no in range(1, report.n_tests + 1):
        test_id = report.tests.get(test_no)
        lines.append(
            f"| {test_no} | {listening_test_title(test_no, fake=report.fake)} | "
            f"{f'`{test_id}`' if test_id else 'not assembled yet'} |"
        )
    lines += [
        "",
        "## Sections",
        "",
        "| Test | Section | Topic | Accent | Status | Runs | Retries | Cost (USD) | Run ID |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for item in report.sections:
        run = item.run
        cost = sum((r.cost_usd for r in item.runs), Decimal("0"))
        lines.append(
            f"| {item.slot.test_no} | {item.slot.section_no} | {item.slot.topic} | "
            f"{item.slot.accent_profile} | {item.status} | {len(item.runs)} | "
            f"{run.retries if run else 0} | {cost:.4f} | {f'`{run.run_id}`' if run else '-'} |"
        )
    return "\n".join(lines) + "\n"


def summary_lines(report: BatchReport) -> list[str]:
    """A plain-text table for the terminal."""
    lines = [f"{'test':<5}{'sec':<5}{'status':<13}{'retries':<9}{'cost_usd':<11}run_id"]
    for item in report.sections:
        run = item.run
        cost = sum((r.cost_usd for r in item.runs), Decimal("0"))
        lines.append(
            f"{item.slot.test_no:<5}{item.slot.section_no:<5}{item.status:<13}"
            f"{run.retries if run else 0:<9}{cost:<11.4f}{run.run_id if run else '-'}"
        )
    lines.append(
        f"tests assembled {len(report.tests)}/{report.n_tests} | "
        f"sections validated {report.status_counts.get('validated', 0)}/{len(report.sections)} | "
        f"cost {report.total_cost:.4f} USD | average retries {report.average_retries:.2f} | "
        f"reject rate {_rate(report.questions_rejected, report.questions_checked)}"
    )
    for test_no, test_id in sorted(report.tests.items()):
        lines.append(f"test {test_no}: test_id={test_id}")
    return lines


# ---------------------------------------------------------------- fake mode

_WORDS_PER_SECOND = 150 / 60  # §9: about 150 words a minute
_PAUSE_S = 0.5
_FAKE_SPEAKERS = {1: ("Anna", "Ben"), 2: ("Clara",), 3: ("Dev", "Erin", "Farid"), 4: ("Grace",)}
_FAKE_WORDS = (
    "harbour", "lantern", "meadow", "copper", "violet",
    "granite", "orchard", "falcon", "canvas", "pepper",
    "willow", "saddle", "comet", "tulip", "marble",
)  # fmt: skip
_ANSWERS = _FAKE_WORDS[:10]  # question k of a section answers _ANSWERS[k]
_DISTRACTORS = _FAKE_WORDS[10:]
_FILLER = "This fake dry run sentence only adds spoken words so the script reaches its length."


def _fact(number: int, answer: str) -> str:
    return f"For question {number}, the answer is {answer}."


def _first_number(section_no: int) -> int:
    return (section_no - 1) * 10 + 1


def _question_types(blueprint_slice: Sequence[Mapping[str, object]]) -> list[QuestionType]:
    requests = [GroupRequest.model_validate(item) for item in blueprint_slice]
    return [request.type for request in requests for _ in range(request.count)]


def fake_script(
    section_no: int, accent: str, blueprint_slice: Sequence[Mapping[str, object]]
) -> Script:
    """A script that passes check_script: right speakers, planted facts, target word count."""
    first = _first_number(section_no)
    facts = [_fact(first + k, answer) for k, answer in enumerate(_ANSWERS)]
    target = target_duration_s(section_no) * _WORDS_PER_SECOND
    fillers = max(0, round((target - sum(len(f.split()) for f in facts)) / len(_FILLER.split())))
    names = _FAKE_SPEAKERS[section_no]
    turns = [
        Turn(
            speaker_id=names[k % len(names)],
            text=" ".join(
                [fact] + [_FILLER] * (fillers // len(facts) + (k < fillers % len(facts)))
            ),
        )
        for k, fact in enumerate(facts)
    ]
    speakers = [
        Speaker(id=name, accent=accent, gender="female" if k % 2 == 0 else "male")
        for k, name in enumerate(names)
    ]
    planted = [
        PlantedFact(id=f"q{first + k}", text=fact, question_type_hint=kind)
        for k, (fact, kind) in enumerate(zip(facts, _question_types(blueprint_slice), strict=True))
    ]
    return Script(turns=turns, speakers=speakers, planted_facts=planted)


@dataclass(frozen=True)
class _TimedTurn:
    speaker_id: str
    text: str
    start_s: float
    end_s: float


@dataclass(frozen=True)
class _FakeAudio:
    turns: list[_TimedTurn]


def _timed(script: Script) -> _FakeAudio:
    turns, clock = [], 0.0
    for turn in script.turns:
        length = len(turn.text.split()) / _WORDS_PER_SECOND
        turns.append(
            _TimedTurn(turn.speaker_id, turn.text, round(clock, 2), round(clock + length, 2))
        )
        clock += length + _PAUSE_S
    return _FakeAudio(turns)


def _fake_synthesize(state: GenerationState, *, session_factory: SessionFactory) -> GenerationState:
    if state.script is None:
        raise ValueError("synthesize_audio needs state.script")
    audio = _timed(state.script)
    with session_factory() as session, session.begin():
        record = Audio(
            storage_key=f"fake/{uuid4()}.mp3",
            duration_s=audio.turns[-1].end_s,
            source="tts",
            speakers=[speaker.model_dump(mode="json") for speaker in state.script.speakers],
            qa_status="pending",
        )
        session.add(record)
        session.flush()
        audio_id = record.id
    return state.model_copy(update={"audio_id": audio_id})


def _fake_transcribe(state: GenerationState) -> GenerationState:
    if state.script is None or state.audio_id is None:
        raise ValueError("transcribe_align needs state.script and state.audio_id")
    transcript = transcript_from_turns(state.script, _timed(state.script), audio_id=state.audio_id)
    return state.model_copy(update={"transcript": transcript})


def _evidence(transcript: Transcript, quote: str) -> Evidence:
    segment = next(segment for segment in transcript.segments if quote in segment.text)
    return Evidence(start_s=segment.start_s, end_s=segment.end_s, quote=quote)


def _fake_group(
    kind: QuestionType, indexes: list[int], section_no: int, transcript: Transcript
) -> KeyedGroup:
    numbers = [_first_number(section_no) + k for k in indexes]
    answers = [_ANSWERS[k] for k in indexes]
    evidence = [_evidence(transcript, _fact(n, a)) for n, a in zip(numbers, answers, strict=True)]
    if is_text_answer(kind):
        questions = [
            Question(
                id=uuid4(), number=n, type=kind, prompt={"label": f"Question {n}"},
                correct_answer=a, accepted_answers=[a], evidence=e, status="validated",
            )
            for n, a, e in zip(numbers, answers, evidence, strict=True)
        ]  # fmt: skip
        group = QuestionGroup(
            id=uuid4(), type=kind, instructions="Write ONE WORD ONLY.",
            word_limit=WordLimit(max_words=1), options=None, n_correct=None,
            image_key=None, template=None, questions=questions,
        )  # fmt: skip
        return KeyedGroup(group=group, validation={}, prompt_versions={"fake": 1})

    size = {QuestionType.MCQ_SINGLE: 3, QuestionType.MCQ_MULTI: 5}.get(kind, len(answers) + 2)
    words = answers + list(_DISTRACTORS[: size - len(answers)])
    shift = numbers[0] % size  # so the key is not always A
    words = words[shift:] + words[:shift]
    keys = [chr(ord("A") + k) for k in range(size)]
    key_of = dict(zip(words, keys, strict=True))
    field = "stem" if kind in {QuestionType.MCQ_SINGLE, QuestionType.MCQ_MULTI} else "item"
    questions = [
        Question(
            id=uuid4(), number=n, type=kind, prompt={field: f"Question {n}"},
            correct_answer=key_of[a], evidence=e, status="validated",
        )
        for n, a, e in zip(numbers, answers, evidence, strict=True)
    ]  # fmt: skip
    group = QuestionGroup(
        id=uuid4(), type=kind, instructions="Choose the correct letter.",
        word_limit=None, options=[Option(key=k, text=w) for k, w in zip(keys, words, strict=True)],
        n_correct=len(questions) if kind == QuestionType.MCQ_MULTI else None,
        image_key="fake/plan.png" if kind.value.endswith("_labelling") else None,
        template=None, questions=questions,
    )  # fmt: skip
    return KeyedGroup(group=group, validation={}, prompt_versions={"fake": 1})


def _fake_questions(state: GenerationState) -> GenerationState:
    if state.transcript is None:
        raise ValueError("generate_questions needs state.transcript")
    groups: list[KeyedGroup] = []
    index = 0
    for item in state.blueprint_slice:
        request = GroupRequest.model_validate(item)
        for size in group_sizes(request):
            indexes = list(range(index, index + size))
            index += size
            groups.append(_fake_group(request.type, indexes, state.section_no, state.transcript))
    return state.model_copy(update={"groups": groups})


def _fake_validate(state: GenerationState) -> GenerationState:
    questions = sum(
        len(group.group.questions) for group in state.groups if isinstance(group, KeyedGroup)
    )
    metrics = ValidationMetrics(
        questions=questions, rejected=0, reject_rate=0.0, by_reason={}, reject_rate_by_reason={}
    )
    validation = SectionValidation(passed=True, feedback=[], metrics=metrics, prompt_version={})
    return state.model_copy(update={"validation": validation})


def fake_nodes(session_factory: SessionFactory) -> dict[str, NodeHandler]:
    """Replace every LLM and audio step; plan, checks, storage and save stay real."""
    return {
        "write_script": lambda state: state.model_copy(
            update={
                "script": fake_script(state.section_no, state.accent_profile, state.blueprint_slice)
            }
        ),
        "synthesize_audio": partial(_fake_synthesize, session_factory=session_factory),
        "transcribe_align": _fake_transcribe,
        "generate_questions": _fake_questions,
        "extract_keys_evidence": lambda state: state,
        "validate_solver": _fake_validate,
    }


def fake_graph_factory(
    checkpointer: BaseCheckpointSaver[str],
    session_factory: SessionFactory,
    overrides: Mapping[str, NodeHandler] | None = None,
) -> GraphFactory:
    nodes = {**fake_nodes(session_factory), **(overrides or {})}
    return lambda: build_generation_graph(
        checkpointer=checkpointer, session_factory=session_factory, node_overrides=nodes
    )
