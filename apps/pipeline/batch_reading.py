"""Sequential, resumable Reading seed generation (§R8)."""

import argparse
import os
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from time import monotonic
from typing import TYPE_CHECKING
from uuid import NAMESPACE_URL, UUID, uuid5

from assemble_reading import AssemblyError, assemble_reading
from batch import HistoryGraph
from graphs.generation import CheckpointedGraph, RunLockedError, run_lock
from graphs.reading_generation import STEPS, build_reading_graph
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres import PostgresSaver
from reading_models import ReadingGenerationState, SolverValidation
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from listening_core.config import daily_budget_usd
from listening_core.db.models import GenerationRun, ListeningTest, Passage, Section
from listening_core.db.session import database_engine
from listening_core.llm.budget import BudgetExceededError
from listening_core.llm.client import (
    LLMClient,
    Message,
    ProviderLimitError,
    ProviderResponse,
    create_llm_client,
    estimate_cost,
)
from listening_core.schemas.reading import ExamType

if TYPE_CHECKING:
    from generate_questions import QuestionGenerationError
    from reading import NODE_REGISTRY
    from reading.check_passage import PassageCheckError
    from reading.plan_passage import load_reading_topics
else:
    from nodes.generate_questions import QuestionGenerationError
    from nodes.reading import NODE_REGISTRY
    from nodes.reading.check_passage import PassageCheckError
    from nodes.reading.plan_passage import load_reading_topics


_LOCK = uuid5(NAMESPACE_URL, "agentic-ielts:reading:batch")
Assembler = Callable[[Session, ExamType, list[GenerationRun]], UUID]


def positive_budget(value: str) -> Decimal:
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError("expected a USD amount") from exc
    if not amount.is_finite() or amount <= 0:
        raise argparse.ArgumentTypeError("budget must be finite and positive")
    return amount


@dataclass
class Budget:
    remaining: Decimal
    charge: Callable[[Decimal], None]

    @contextmanager
    def reserve(self, bound: Decimal) -> Iterator[Callable[[Decimal], None]]:
        """Persist before sending. Retain the bound when the outcome is unknown."""
        if bound > self.remaining:
            raise BudgetExceededError("Reading batch budget cannot cover the next request")
        self.charge(bound)
        self.remaining -= bound

        def settle(actual: Decimal) -> None:
            self.charge(actual - bound)
            self.remaining += bound - actual

        yield settle


class _MeteredProvider:
    """Enforce the batch cap on each provider attempt, including repairs and retries."""

    def __init__(self, client: LLMClient, budget: Budget) -> None:
        self.provider = client.provider
        self.name = self.provider.name
        self.prices = client.prices
        self.budget = budget

    def complete(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> ProviderResponse:
        # Same conservative UTF-8 bound as the shared daily reservation (§10).
        tokens = 32 + sum(32 + len(m["content"].encode()) for m in messages)
        bound = estimate_cost(self.prices, model, tokens, max_tokens)
        if bound is None:
            raise BudgetExceededError("Unpriced model")
        with self.budget.reserve(Decimal(str(bound))) as settle:
            result = self.provider.complete(
                messages,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
                json_mode=json_mode,
            )
            actual = estimate_cost(self.prices, model, result.input_tokens, result.output_tokens)
            if actual is not None:
                settle(Decimal(str(actual)))
            return result


def _plan(db: Session, exam: ExamType, tests: int) -> tuple[list[UUID], Decimal]:
    """Recover each slot by stable ID before selecting any new topics."""
    runs = {r.id: r for r in db.scalars(select(GenerationRun).filter_by(module="reading"))}
    used = {" ".join(t.casefold().split()) for t in db.scalars(select(Passage.topic))}
    used.update(" ".join(r.topic.casefold().split()) for r in runs.values())
    library = load_reading_topics()[exam]
    ids: list[UUID] = []
    spent = Decimal(0)
    for test in range(1, tests + 1):
        for section in (1, 2, 3):
            run_id = uuid5(_LOCK, f"{exam}/{test}/{section}")
            while run_id in runs:
                previous = runs[run_id]
                spent += previous.cost_usd
                if previous.status != "needs_human":
                    break
                # A fresh invocation after review replaces just the rejected slot.
                run_id = uuid5(run_id, "replacement")
            if run_id not in runs:
                topic = next(
                    (
                        t.topic
                        for t in library
                        if t.section == section and " ".join(t.topic.casefold().split()) not in used
                    ),
                    None,
                )
                if topic is None:
                    raise ValueError(f"No unused {exam} topic for section {section}")
                used.add(" ".join(topic.casefold().split()))
                initial = ReadingGenerationState(exam_type=exam, section_no=section, topic=topic)
                db.add(
                    GenerationRun(
                        id=run_id,
                        module="reading",
                        section_no=section,
                        topic=topic,
                        state=initial.model_dump(mode="json"),
                        status="running",
                        retries=0,
                        cost_usd=Decimal(0),
                    )
                )
            ids.append(run_id)
    return ids, spent


def _section(
    run_id: UUID, sessions: sessionmaker[Session], budget: Budget, graph: CheckpointedGraph
) -> bool:
    with sessions() as db:
        row = db.get_one(GenerationRun, run_id)
        if row.status == "validated":
            return True
        initial = ReadingGenerationState.model_validate(row.state)
    config: RunnableConfig = {"configurable": {"thread_id": f"reading:{run_id}"}}
    snapshot = graph.get_state(config)
    started = monotonic()
    rejection: PassageCheckError | QuestionGenerationError | None = None
    if snapshot.values and not snapshot.next:
        result = snapshot.values
    else:
        if budget.remaining <= 0:
            raise BudgetExceededError("Reading batch budget reached")
        try:
            result = graph.invoke(None if snapshot.values else initial, config)
        except (PassageCheckError, QuestionGenerationError) as exc:
            # The writer exhausted its own retries. Keep prior solver rounds and charges.
            # Budget and provider stops must propagate so this same thread can resume.
            rejection = exc
            result = graph.get_state(config).values
    state = ReadingGenerationState.model_validate(result)
    if rejection is not None:
        state.status = "needs_human"
    if state.status == "validated" and not (state.validation and state.validation.passed):
        raise ValueError("Missing passing solver verdict")
    if state.status not in ("validated", "needs_human"):
        raise ValueError(f"Unexpected section status {state.status}")
    with sessions.begin() as db:
        row = db.get_one(GenerationRun, run_id)
        row.status, row.retries = state.status, state.retry_count
        state.cost_usd = row.cost_usd
        row.state = state.model_dump(mode="json", serialize_as_any=True)
    # A rejected writer never reached the solver for this round.
    attempts = state.retry_count if rejection is not None else state.retry_count + 1
    print(
        f"run={run_id} section={state.section_no} status={state.status} "
        f"attempts={attempts} needs_human={int(state.status == 'needs_human')} "
        f"cost_usd={state.cost_usd} seconds={monotonic() - started:.2f}"
    )
    if rejection is not None:
        for note in rejection.errors:
            print(f"run={run_id} reject={note}")
    # LangGraph retains only the last solver result in the final state.
    if isinstance(graph, HistoryGraph):
        for checkpoint in graph.get_state_history(config):
            if checkpoint.next not in (("generate_questions",), ("needs_human",)):
                continue
            verdict = checkpoint.values.get("validation")
            if verdict:
                for note in SolverValidation.model_validate(verdict).feedback:
                    print(f"run={run_id} reject={note}")
    return state.status == "validated"


def _report_refusal(db: Session, rows: list[GenerationRun]) -> None:
    for row in rows:
        words = db.scalar(
            select(Passage.word_count)
            .join(Section, Section.passage_id == Passage.id)
            .where(Section.test_id == row.test_id, Section.section_no == row.section_no)
        )
        print(
            f"run={row.id} section={row.section_no} word_count={words}",
            file=sys.stderr,
        )
    print("After review, use --replace-run RUN_ID for one section.", file=sys.stderr)


def _replace_refused(
    db: Session, exam: ExamType, ids: list[UUID], run_id: UUID, assemble: Assembler
) -> None:
    """Only retire an active source if the same three sections still fail assembly."""
    if run_id not in ids:
        raise ValueError("--replace-run must name an active run in this batch")
    test_index, section_index = divmod(ids.index(run_id), 3)
    start = test_index * 3
    rows = [db.get_one(GenerationRun, key) for key in ids[start : start + 3]]
    if (
        any(r.status != "validated" or r.test_id is None for r in rows)
        or len({r.test_id for r in rows}) != 3
    ):
        raise ValueError("--replace-run requires three validated, unassembled sections")
    try:
        assemble(db, exam, rows)
    except AssemblyError:
        # Follow the existing replacement chain so the old topic and cost stay accounted for.
        selected = rows[section_index]
        selected.status = "needs_human"
        selected.state = {**selected.state, "status": selected.status}
    else:
        # Raising rolls back the trial assembly with the enclosing planning transaction.
        raise ValueError("--replace-run refused: assembly succeeds, resume without the flag")


def run_batch(
    exam: ExamType,
    tests: int,
    budget_usd: Decimal,
    sessions: sessionmaker[Session],
    graph_factory: Callable[[Budget], CheckpointedGraph],
    assemble: Assembler,
    *,
    replace_run: UUID | None = None,
) -> list[UUID]:
    """Target N drafts in total. The CLI holds the Reading advisory lock across the batch."""
    if tests < 1 or not budget_usd.is_finite() or budget_usd <= 0:
        raise ValueError("Expected a positive test count and budget")
    if tests > len(load_reading_topics()[exam]) // 3:
        raise ValueError("Not enough Reading topics for this many tests")
    with sessions.begin() as db:
        ids, spent = _plan(db, exam, tests)
        if replace_run is not None:
            if spent >= budget_usd:
                raise BudgetExceededError("Reading batch budget reached")
            _replace_refused(db, exam, ids, replace_run, assemble)
            ids, spent = _plan(db, exam, tests)
    remaining = budget_usd - spent
    completed: list[UUID] = []
    for start in range(0, len(ids), 3):
        row_ids = ids[start : start + 3]
        for run_id in row_ids:

            def charge(delta: Decimal, key: UUID = run_id) -> None:
                with sessions.begin() as db:
                    db.get_one(GenerationRun, key).cost_usd += delta

            budget = Budget(remaining, charge)
            if not _section(run_id, sessions, budget, graph_factory(budget)):
                return completed
            remaining = budget.remaining
        with sessions.begin() as db:
            rows = [db.get_one(GenerationRun, key) for key in row_ids]
            existing = {r.test_id for r in rows}
            if len(existing) == 1 and rows[0].test_id is not None:
                test_id = rows[0].test_id
            else:
                try:
                    test_id = assemble(db, exam, rows)
                except AssemblyError:
                    _report_refusal(db, rows)
                    raise
                draft = db.get_one(ListeningTest, test_id)
                if (draft.module, draft.exam_type, draft.status) != ("reading", exam, "draft"):
                    raise ValueError("Assembly must create a draft of the requested Reading exam")
                for row in rows:
                    row.test_id = test_id
        completed.append(test_id)
        print(f"exam_type={exam} test={len(completed)} test_id={test_id}")
    return completed


def _assemble(db: Session, exam: ExamType, runs: list[GenerationRun]) -> UUID:
    # Each bank run initially links its own single-section draft.
    ids = [
        db.scalars(
            select(Section.id).where(
                Section.test_id == run.test_id, Section.section_no == run.section_no
            )
        ).one()
        for run in runs
    ]
    # Keep assembly and completion links in one transaction, even on a crash.
    factory = sessionmaker(bind=db.connection(), join_transaction_mode="create_savepoint")
    return assemble_reading(factory, ids)


def command(
    exam: ExamType, tests: int, budget_usd: Decimal, replace_run: UUID | None = None
) -> int:
    missing = [n for n in (*STEPS, "save_to_bank") if n not in NODE_REGISTRY]
    if missing:
        print("Incomplete Reading registry: " + ", ".join(missing), file=sys.stderr)
        return 1
    try:
        for name in (
            "DATABASE_URL",
            "LLM_API_KEY",
            "LLM_PROVIDER",
            "LLM_MODEL_GENERATOR",
            "LLM_MODEL_VALIDATOR",
        ):
            if not os.getenv(name, "").strip():
                raise ValueError(f"{name} is required")
        if not daily_budget_usd():
            raise ValueError("Set a positive LLM_DAILY_BUDGET_USD")
        engine = database_engine()
        try:
            with (
                run_lock(engine, _LOCK),
                PostgresSaver.from_conn_string(os.environ["DATABASE_URL"]) as saver,
            ):
                saver.setup()

                def graph(budget: Budget) -> CheckpointedGraph:
                    client = create_llm_client(offline=True)
                    client.provider = _MeteredProvider(client, budget)
                    return build_reading_graph(
                        llm=client, checkpointer=saver, session_factory=sessionmaker(engine)
                    )

                done = run_batch(
                    exam,
                    tests,
                    budget_usd,
                    sessionmaker(engine),
                    graph,
                    _assemble,
                    replace_run=replace_run,
                )
                return 0 if len(done) == tests else 1
        finally:
            engine.dispose()
    except (BudgetExceededError, ProviderLimitError) as exc:
        print(f"Budget or provider stop: {exc}", file=sys.stderr)
        return 3
    except (RunLockedError, ValueError, ImportError) as exc:
        print(f"Reading batch: {exc}", file=sys.stderr)
        return 1
