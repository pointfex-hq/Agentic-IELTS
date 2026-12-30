"""Reading batch orchestration with a real graph, fake LLM and rolled-back PostgreSQL."""

from collections.abc import Iterator
from decimal import Decimal
from typing import TYPE_CHECKING
from unittest.mock import Mock
from uuid import UUID

import cli
import pytest
from alembic import command
from alembic.config import Config
from assemble_reading import AssemblyError
from batch_reading import Budget, _assemble, _MeteredProvider, run_batch
from graphs.generation import CheckpointedGraph
from graphs.reading_generation import build_reading_graph
from langgraph.checkpoint.memory import InMemorySaver
from reading_models import PassageDraft, ReadingGenerationState, SolverValidation
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from listening_core.config import ModelPrice
from listening_core.db.models import GenerationRun, ListeningTest, Question, QuestionGroup, Section
from listening_core.db.session import database_engine
from listening_core.llm.budget import BudgetExceededError
from listening_core.llm.client import LLMClient, ProviderLimitError, ProviderResponse
from listening_core.llm.fake import FakeCall, FakeLLMClient
from listening_core.schemas.reading import ExamType

if TYPE_CHECKING:
    import test_reading_pipeline_smoke as smoke
    from reading import NODE_REGISTRY
    from reading.plan_passage import load_reading_topics
else:
    from nodes.reading import NODE_REGISTRY
    from nodes.reading.plan_passage import load_reading_topics

    from apps.pipeline.tests import test_reading_pipeline_smoke as smoke


@pytest.fixture
def sessions() -> Iterator[sessionmaker[Session]]:
    command.upgrade(Config("apps/api/alembic.ini"), "head")
    engine = database_engine()
    try:
        with engine.connect() as connection:
            tx = connection.begin()
            try:
                yield sessionmaker(bind=connection, join_transaction_mode="create_savepoint")
            finally:
                tx.rollback()
    finally:
        engine.dispose()


class FakeBank:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.calls: list[str] = []
        self.saved: list[str] = []
        self.crash_at = 0
        self.rejected = False
        self.reject_first = False
        self.saver = InMemorySaver()
        self.llm = FakeLLMClient()
        self.patch = monkeypatch
        for key in list(NODE_REGISTRY):
            monkeypatch.delitem(NODE_REGISTRY, key)

    def graph(self, budget: Budget) -> CheckpointedGraph:
        def solve(state: ReadingGenerationState, *, llm: FakeLLMClient) -> ReadingGenerationState:
            if self.crash_at == len(self.calls) + 1:
                raise RuntimeError("power loss")
            with budget.reserve(Decimal("0.25")) as settle:
                self.calls.append(state.topic)
                reject = self.rejected or (self.reject_first and len(self.calls) == 1)
                llm.add(
                    SolverValidation,
                    SolverValidation(
                        passed=not reject,
                        feedback=["solver_mismatch"] if reject else [],
                    ),
                )
                state.validation = llm.generate_structured(
                    SolverValidation,
                    "solve",
                    state.topic,
                    model="fake",
                    temperature=0,
                    max_tokens=10,
                )
                settle(Decimal("0.20"))
            return state

        def save(state: ReadingGenerationState) -> ReadingGenerationState:
            self.saved.append(state.topic)
            return state

        self.patch.setitem(NODE_REGISTRY, "validate_solver", solve)
        self.patch.setitem(NODE_REGISTRY, "save_to_bank", save)
        return build_reading_graph(llm=self.llm, checkpointer=self.saver)

    def assemble(self, session: Session, exam: ExamType, runs: list[GenerationRun]) -> UUID:
        assert [run.section_no for run in runs] == [1, 2, 3]
        assert all(r.status == "validated" and r.topic in self.saved for r in runs)
        draft = ListeningTest(
            module="reading", exam_type=exam, title="Offline test", status="draft", blueprint={}
        )
        session.add(draft)
        session.flush()
        return draft.id


@pytest.mark.parametrize("exam", ["academic", "general"])
def test_resume(
    sessions: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, exam: ExamType
) -> None:
    bank = FakeBank(monkeypatch)
    used = next(t.topic for t in load_reading_topics()[exam] if t.section == 1)
    with sessions.begin() as db:
        db.add(
            GenerationRun(
                module="reading",
                topic=used,
                section_no=1,
                status="validated",
                cost_usd=Decimal(0),
                retries=0,
                state={},
            )
        )
    bank.crash_at = 5
    with pytest.raises(RuntimeError, match="power loss"):
        run_batch(exam, 2, Decimal(2), sessions, bank.graph, bank.assemble)
    assert len(bank.saved) == 4
    bank.crash_at = 0
    ids = run_batch(exam, 2, Decimal(2), sessions, bank.graph, bank.assemble)
    assert len(set(ids)) == 2
    assert run_batch(exam, 2, Decimal(2), sessions, bank.graph, bank.assemble) == ids
    assert len(bank.calls) == len(set(bank.saved)) == 6
    assert used not in bank.calls
    with sessions() as db:
        drafts = db.scalars(select(ListeningTest).where(ListeningTest.id.in_(ids))).all()
        assert len(drafts) == 2 and all(d.status == "draft" and d.exam_type == exam for d in drafts)


def test_budget(sessions: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> None:
    bank = FakeBank(monkeypatch)
    for _ in range(2):
        with pytest.raises(BudgetExceededError):
            run_batch("academic", 2, Decimal("0.44"), sessions, bank.graph, bank.assemble)
        assert len(bank.llm.calls) == 1
    assert len(run_batch("academic", 2, Decimal(2), sessions, bank.graph, bank.assemble)) == 2
    assert len(bank.saved) == 6


def test_human_review(
    sessions: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bank = FakeBank(monkeypatch)
    bank.rejected = True
    assert not run_batch("general", 1, Decimal(2), sessions, bank.graph, bank.assemble)
    assert not bank.saved and len(bank.calls) == 3
    assert "solver_mismatch" in capsys.readouterr().out
    bank.rejected = False
    assert len(run_batch("general", 1, Decimal(2), sessions, bank.graph, bank.assemble)) == 1
    assert bank.calls[0] not in bank.saved


def test_assembly_rollback_and_retry_log(
    sessions: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bank = FakeBank(monkeypatch)
    bank.reject_first = True
    attempted: list[UUID] = []

    def crash(db: Session, exam: ExamType, rows: list[GenerationRun]) -> UUID:
        attempted.append(bank.assemble(db, exam, rows))
        raise RuntimeError("assembly interrupted")

    with pytest.raises(RuntimeError, match="assembly interrupted"):
        run_batch("academic", 1, Decimal(2), sessions, bank.graph, crash)
    assert "reject=solver_mismatch" in capsys.readouterr().out
    with sessions() as db:
        assert db.get(ListeningTest, attempted[0]) is None
    assert len(run_batch("academic", 1, Decimal(2), sessions, bank.graph, bank.assemble)) == 1
    assert len(bank.calls) == 4 and len(bank.saved) == 3


def test_attempt_reservation_and_settlement() -> None:
    client = Mock(spec=LLMClient)
    client.provider = Mock()
    client.prices = {"fake": ModelPrice(input_per_mtok=1, output_per_mtok=1)}
    client.provider.complete.return_value = ProviderResponse("{}", 10, 5, None, "fake")
    charges: list[Decimal] = []
    budget = Budget(Decimal("0.000080"), charges.append)
    provider = _MeteredProvider(client, budget)

    def request() -> None:
        provider.complete(
            [{"content": "x"}], model="fake", temperature=0, max_tokens=10, json_mode=True
        )

    request()
    assert sum(charges) == Decimal("0.000015")
    with pytest.raises(BudgetExceededError):
        request()
    client.provider.complete.assert_called_once()


def test_batch_command_refuses_missing_nodes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delitem(NODE_REGISTRY, "plan_passage")
    assert (
        cli.main(
            ["reading", "batch", "--exam-type", "academic", "--tests", "3", "--budget-usd", "1"]
        )
        == 1
    )


@pytest.mark.parametrize("amount", ["0", "-1", "NaN", "Infinity", "oops"])
def test_invalid_budget(amount: str) -> None:
    with pytest.raises(SystemExit) as error:
        cli.main(
            ["reading", "batch", "--exam-type", "academic", "--tests", "2", "--budget-usd", amount]
        )
    assert error.value.code == 2


def _client(exam: ExamType, section: int) -> FakeLLMClient:
    return FakeLLMClient(
        {
            "FactSheet": {
                "claims": [
                    {"id": str(i), "kind": "detail", "text": f"Route {i} admits walkers."}
                    for i in range(14)
                ],
                "planned_absent": ["Hours", "Fees", "Guides", "Dogs"],
                "forbidden_terms": ["tunnel", "bicycle", "taxi"],
            },
            "PassageDraft": smoke._passage(exam, section),
            "GeneratedGroup": smoke._questions,
            "GroupKeys": smoke._keys,
            "SolverAnswers": smoke._solutions,
        }
    )


@pytest.mark.parametrize(
    ("schema", "calls", "rule"),
    [("PassageDraft", 2, "passage_words"), ("GeneratedGroup", 4, "question_count")],
)
def test_exhausted_writer(
    sessions: sessionmaker[Session],
    capsys: pytest.CaptureFixture[str],
    schema: str,
    calls: int,
    rule: str,
) -> None:
    client = _client("academic", 1)
    if schema == "PassageDraft":
        client.add(
            schema,
            {"texts": [{"heading": "Route", "paragraphs": [{"label": "A", "text": "Short."}]}]},
        )
    else:
        client.add(
            schema,
            {
                "type": "true_false_not_given",
                "instructions": "Choose the best answer.",
                "questions": [{"prompt": {"statement": "The path is open."}}],
            },
        )

    def graph(budget: Budget) -> CheckpointedGraph:
        return build_reading_graph(
            llm=client, session_factory=sessions, checkpointer=InMemorySaver()
        )

    assert not run_batch("academic", 1, Decimal(1), sessions, graph, _assemble)
    assert sum(c.schema_name == schema for c in client.calls) == calls
    with sessions() as db:
        run = db.scalars(
            select(GenerationRun).filter_by(status="needs_human", module="reading")
        ).one()
        assert run.test_id is None and run.state["status"] == "needs_human"
        output = capsys.readouterr().out
        assert (
            f"run={run.id} section=1 status=needs_human attempts=0 needs_human=1 cost_usd="
            in output
        )
        assert " seconds=" in output and f"run={run.id} reject=[{rule}]" in output
        rejected_topic = run.topic

    # An explicit restart after review replaces only the rejected slot.
    _check_seed_batch(sessions, "academic", 1)
    with sessions() as db:
        validated = db.scalars(
            select(GenerationRun).filter_by(status="validated", module="reading", section_no=1)
        ).one()
        assert validated.topic != rejected_topic


@pytest.mark.parametrize("error", [BudgetExceededError, ProviderLimitError])
def test_interrupted_writer_resumes(
    sessions: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    error: type[Exception],
    capsys: pytest.CaptureFixture[str],
) -> None:
    bank = FakeBank(monkeypatch)
    planned: list[str] = []

    def plan(state: ReadingGenerationState) -> ReadingGenerationState:
        planned.append(state.topic)
        return state

    def interrupt(state: ReadingGenerationState) -> ReadingGenerationState:
        raise error("limit")

    monkeypatch.setitem(NODE_REGISTRY, "plan_passage", plan)
    monkeypatch.setitem(NODE_REGISTRY, "write_passage", interrupt)
    with pytest.raises(error, match="limit"):
        run_batch("academic", 1, Decimal(1), sessions, bank.graph, bank.assemble)
    assert "reject=" not in capsys.readouterr().out
    with sessions() as db:
        run = db.scalars(select(GenerationRun).filter_by(topic=planned[0])).one()
        assert run.status == "running"
        run_id = run.id
    monkeypatch.delitem(NODE_REGISTRY, "write_passage")
    ids = run_batch("academic", 1, Decimal(1), sessions, bank.graph, bank.assemble)
    assert planned == bank.saved and len(planned) == 3
    with sessions() as db:
        assert db.get_one(GenerationRun, run_id).test_id == ids[0]


def test_replacement_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    command = Mock(return_value=0)
    monkeypatch.setattr("batch_reading.command", command)
    run_id = UUID(int=1)
    args = [
        "reading",
        "batch",
        "--exam-type",
        "academic",
        "--tests",
        "3",
        "--budget-usd",
        "7",
        "--replace-run",
    ]
    assert cli.main([*args, str(run_id)]) == 0
    command.assert_called_once_with("academic", 3, Decimal(7), run_id)
    with pytest.raises(SystemExit):
        cli.main([*args, "invalid"])
    command.assert_called_once()


def test_replace_one_after_assembly_refusal(
    sessions: sessionmaker[Session], capsys: pytest.CaptureFixture[str]
) -> None:
    clients: list[FakeLLMClient] = []

    def graph(budget: Budget) -> CheckpointedGraph:
        section = len(clients) % 3 + 1
        client = _client("academic", section)
        clients.append(client)

        def passage(call: FakeCall) -> PassageDraft:
            if len(clients) > 3:
                # The retired middle section still counts towards the cumulative cap.
                assert budget.remaining == Decimal("0.25")
            with budget.reserve(Decimal("0.25")) as settle:
                draft = PassageDraft.model_validate(smoke._passage("academic", section))
                if len(clients) <= 3:
                    # Drop one 11-word sentence per paragraph: 8 x 89 = 712.
                    for paragraph in draft.texts[0].paragraphs:
                        paragraph.text = paragraph.text.rsplit(" ", 11)[0]
                settle(Decimal("0.25"))
                return draft

        client.add("PassageDraft", passage)
        return build_reading_graph(
            llm=client, session_factory=sessions, checkpointer=InMemorySaver()
        )

    def batch(replace: UUID | None = None, cap: str = "1") -> list[UUID]:
        return run_batch(
            "academic", 1, Decimal(cap), sessions, graph, _assemble, replace_run=replace
        )

    with pytest.raises(AssemblyError, match="whole test: expected 2150-2750 words, got 2136"):
        batch()
    output = capsys.readouterr().err
    with sessions() as db:
        rows = db.scalars(
            select(GenerationRun).filter_by(module="reading").order_by(GenerationRun.section_no)
        ).all()
        first, middle, last = [row.id for row in rows]
        for row in rows:
            assert f"run={row.id} section={row.section_no} word_count=712" in output
    assert all(client.calls for client in clients)
    with pytest.raises(AssemblyError):
        batch()
    assert not any(client.calls for client in clients[3:])
    with pytest.raises(BudgetExceededError):
        batch(middle, cap="0.75")
    assert not any(client.calls for client in clients[3:])

    (draft_id,) = batch(middle)
    assert [bool(c.calls) for c in clients[-3:]] == [False, True, False]
    with sessions() as db:
        assert db.get_one(ListeningTest, draft_id).status == "draft"
        linked = set(db.scalars(select(GenerationRun.id).filter_by(test_id=draft_id)))
        assert len(linked) == 3 and {first, last} <= linked and middle not in linked
        assert db.get_one(GenerationRun, middle).cost_usd == Decimal("0.25")
    for stale in (middle, first):
        with pytest.raises(ValueError, match="--replace-run"):
            batch(stale, cap="2")
    assert batch() == [draft_id]
    assert not any(client.calls for client in clients[-3:])


def test_seed_library(sessions: sessionmaker[Session]) -> None:
    # Exercise all registered nodes, including the real R-23 bank and assembly.
    _check_seed_batch(sessions, "academic", 3)
    _check_seed_batch(sessions, "general", 2)


def _check_seed_batch(sessions: sessionmaker[Session], exam: ExamType, count: int) -> None:
    clients: list[FakeLLMClient] = []

    def graph(budget: Budget) -> CheckpointedGraph:
        section = next(sections)
        client = _client(exam, section)
        clients.append(client)
        return build_reading_graph(
            llm=client, session_factory=sessions, checkpointer=InMemorySaver()
        )

    sections = iter([1, 2, 3] * count)
    ids = run_batch(exam, count, Decimal(1), sessions, graph, _assemble)
    assert len(set(ids)) == count
    clients.clear()
    sections = iter([1, 2, 3] * count)
    assert run_batch(exam, count, Decimal(1), sessions, graph, _assemble) == ids
    assert not any(client.calls for client in clients)
    with sessions() as db:
        for test_id in ids:
            draft = db.get_one(ListeningTest, test_id)
            assert (draft.status, draft.exam_type) == ("draft", exam)
            copies = db.scalars(select(Section.id).where(Section.test_id == test_id)).all()
            assert len(copies) == 3
            numbers = db.scalars(
                select(Question.number)
                .join(QuestionGroup, QuestionGroup.id == Question.group_id)
                .where(QuestionGroup.section_id.in_(copies))
                .order_by(Question.number)
            ).all()
            assert list(numbers) == list(range(1, 41))
