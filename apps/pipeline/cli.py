"""Command-line entry point for the Listening generation pipeline."""

import argparse
import logging
import os
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from assemble import assemble_sections
from batch import (
    GraphFactory,
    build_report,
    fake_graph_factory,
    history_reader,
    plan_batch,
    render_report,
    run_batch,
    summary_lines,
)
from graphs.generation import (
    UNAVAILABLE_NODES,
    CheckpointedGraph,
    GenerationState,
    RunLockedError,
    SessionFactory,
    build_generation_graph,
    resume_generation,
    run_generation,
)
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from qa.audio_qa import AudioQAError, QAReport, qa_audio
from sqlalchemy import Engine, desc, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from listening_core.config import load_llm_settings
from listening_core.db.models import GenerationRun, Section
from listening_core.db.session import database_engine
from listening_core.llm.client import create_llm_client

if TYPE_CHECKING:
    from audio_qa import check_stored_audio
    from plan_section import target_duration_s, topic_library
    from synthesize_audio import audio_setup_problem, voice_setup_problem
    from validate_solver import solver_model
else:
    from nodes.audio_qa import check_stored_audio
    from nodes.plan_section import target_duration_s, topic_library
    from nodes.synthesize_audio import audio_setup_problem, voice_setup_problem
    from nodes.validate_solver import solver_model


DEFAULT_REPORT = Path("docs/reports/seed-library.md")
# Exit codes of `batch`: everything assembled, some unfinished, LLM budget or limit used up.
BATCH_COMPLETE, BATCH_INCOMPLETE, BATCH_BUDGET_STOPPED = 0, 1, 3
# Exit codes of `qa`: the clip passes, fails a check, or could not be checked at all.
QA_PASS, QA_FAIL, QA_ERROR = 0, 1, 2
# Each running section holds a pooled connection for its run lock, and the default pool
# has 15 (5 + 10 overflow); 8 leaves room for the batch lock and the nodes' own sessions.
MAX_CONCURRENCY = 8


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="listening-gen")
    commands = parser.add_subparsers(dest="command", required=True)

    reading = commands.add_parser("reading", help="Reading generation with stub nodes")
    actions = reading.add_subparsers(dest="action", required=True)
    reading_batch = actions.add_parser("batch", help="resume or generate draft Reading tests")
    reading_batch.add_argument("--exam-type", choices=("academic", "general"), required=True)
    reading_batch.add_argument(
        "--tests", type=_positive_int, required=True, help="target draft count"
    )
    reading_batch.add_argument("--budget-usd", required=True, help="cumulative batch spending cap")
    reading_batch.add_argument(
        "--replace-run",
        type=UUID,
        metavar="RUN_ID",
        help="after assembly refusal, replace one section by run ID and retain prior spend",
    )
    assemble_test = actions.add_parser(
        "assemble", help="assemble validated sections 1, 2 and 3 into a draft Reading test"
    )
    assemble_test.add_argument(
        "--sections",
        nargs="+",
        required=True,
        metavar="SECTION_ID",
        help="three section IDs of one exam type, separated by spaces or commas",
    )
    for action in ("section", "resume", "status"):
        command = actions.add_parser(action)
        command.add_argument("--fake", action="store_true", help="use FakeLLMClient")
        if action == "section":
            command.add_argument("--exam-type", choices=("academic", "general"), required=True)
            command.add_argument("--section", type=int, choices=range(1, 4), required=True)
        else:
            command.add_argument("run_id", type=UUID, nargs="?")

    section = commands.add_parser("section", help="generate one Listening section")
    section.add_argument("--number", type=int, required=True, choices=range(1, 5))
    section.add_argument("--topic")

    resume = commands.add_parser("resume", help="resume a checkpointed generation run")
    resume.add_argument("run_id", type=UUID)

    assemble = commands.add_parser("assemble", help="assemble four section IDs into a draft test")
    assemble.add_argument(
        "--sections",
        nargs="+",
        required=True,
        metavar="SECTION_ID",
        help="four section IDs from `status`, separated by spaces or commas",
    )

    commands.add_parser("status", help="list generation runs")

    batch = commands.add_parser(
        "batch", help="generate full tests (4 sections each), assemble them and write a report"
    )
    batch.add_argument("--tests", type=_positive_int, required=True, help="number of full tests")
    batch.add_argument(
        "--concurrency",
        type=_concurrency,
        default=4,
        help=f"section runs at a time, 1 to {MAX_CONCURRENCY} (default 4)",
    )
    batch.add_argument(
        "--fake",
        action="store_true",
        help="dry run with placeholder script, audio and questions: no LLM or TTS calls",
    )
    batch.add_argument(
        "--report",
        type=Path,
        default=DEFAULT_REPORT,
        help=f"Markdown report to write (default {DEFAULT_REPORT})",
    )

    qa = commands.add_parser(
        "qa", help="check loudness, peaks, silence, duration and pace of one audio file"
    )
    qa.add_argument(
        "audio",
        metavar="AUDIO_ID|PATH",
        help="an audios ID (the result is saved on its row) or a local file (only printed)",
    )
    qa.add_argument(
        "--section",
        type=int,
        choices=range(1, 5),
        help="section number, for the target duration (default: the section using the audio)",
    )
    return parser


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def _concurrency(value: str) -> int:
    number = _positive_int(value)
    if number > MAX_CONCURRENCY:
        raise argparse.ArgumentTypeError(f"must be at most {MAX_CONCURRENCY}")
    return number


def section_ids(values: Sequence[str]) -> list[UUID]:
    """Parse section IDs given as separate arguments, comma-separated, or both."""
    return [UUID(part) for value in values for part in value.split(",") if part.strip()]


def _postgres_dsn() -> str:
    url = make_url(os.environ["DATABASE_URL"])
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


def run_lines(session_factory: Callable[[], Session], run_id: UUID | None = None) -> list[str]:
    """One line per run, with the section and test IDs once the section is saved."""
    with session_factory() as session:
        query = select(GenerationRun).order_by(desc(GenerationRun.created_at))
        if run_id is not None:
            query = query.where(GenerationRun.id == run_id)
        runs = session.scalars(query).all()
        test_ids = [run.test_id for run in runs if run.test_id is not None]
        saved = {
            test_id: section_id
            for test_id, section_id in session.execute(
                select(Section.test_id, Section.id).where(Section.test_id.in_(test_ids))
            )
        }
    lines = []
    for run in runs:
        line = (
            f"run_id={run.id} section={run.section_no} status={run.status} "
            f"retries={run.retries} cost_usd={run.cost_usd}"
        )
        if run.test_id is not None:
            line += f" section_id={saved.get(run.test_id, '-')} test_id={run.test_id}"
        lines.append(line)
    return lines


def _print_status(session_factory: sessionmaker[Session]) -> None:
    lines = run_lines(session_factory)
    print("\n".join(lines) if lines else "No generation runs.")


def _announce(run_id: UUID) -> None:
    print(f"run_id={run_id}", flush=True)


def _run_generation_command(
    command: str,
    args: argparse.Namespace,
    engine: Engine,
    session_factory: sessionmaker[Session],
) -> None:
    settings = load_llm_settings()
    llm = create_llm_client(settings, offline=True)
    if not settings.model_generator:
        raise ValueError("Set LLM_MODEL_GENERATOR before generating a section")
    selected_validator = solver_model(settings)
    with PostgresSaver.from_conn_string(_postgres_dsn()) as checkpointer:
        checkpointer.setup()
        graph = build_generation_graph(
            checkpointer=checkpointer,
            llm=llm,
            generator_model=settings.model_generator,
            validator_model=selected_validator,
            session_factory=session_factory,
        )
        if command == "section":
            initial = GenerationState(section_no=args.number, topic=args.topic or "")
            run_id, _ = run_generation(
                graph, initial, session_factory, engine=engine, on_start=_announce
            )
        else:
            run_id = args.run_id
            _announce(run_id)
            resume_generation(graph, run_id, session_factory, engine=engine)
    print("\n".join(run_lines(session_factory, run_id)))


def _real_graph_factory(
    checkpointer: BaseCheckpointSaver[str], session_factory: SessionFactory
) -> GraphFactory:
    settings = load_llm_settings()
    if not settings.model_generator:
        raise ValueError("Set LLM_MODEL_GENERATOR before generating a section")
    validator = solver_model(settings)

    # A client per run: each run's cost is read from its own client's usage log.
    def build() -> CheckpointedGraph:
        return build_generation_graph(
            checkpointer=checkpointer,
            llm=create_llm_client(settings, offline=True),
            generator_model=settings.model_generator,
            validator_model=validator,
            session_factory=session_factory,
        )

    return build


def _batch_command(args: argparse.Namespace) -> str:
    fake = " --fake" if args.fake else ""
    return f"listening-gen batch --tests {args.tests} --concurrency {args.concurrency}{fake}"


def _run_batch_command(
    args: argparse.Namespace, engine: Engine, session_factory: sessionmaker[Session]
) -> int:
    slots = plan_batch(args.tests, fake=args.fake)
    with PostgresSaver.from_conn_string(_postgres_dsn()) as checkpointer:
        checkpointer.setup()
        graphs = (
            fake_graph_factory(checkpointer, session_factory)
            if args.fake
            else _real_graph_factory(checkpointer, session_factory)
        )
        result = run_batch(
            slots,
            graph_factory=graphs,
            session_factory=session_factory,
            engine=engine,
            concurrency=args.concurrency,
            fake=args.fake,
        )
        report = build_report(
            result,
            session_factory,
            history_reader(checkpointer),
            fake=args.fake,
            command=_batch_command(args),
            now=datetime.now(UTC),
        )
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(render_report(report), encoding="utf-8")
    print("\n".join(summary_lines(report)))
    print(f"report: {args.report}")
    if result.budget_stopped:
        print(
            "listening-gen: stopped because the daily LLM budget or the LLM provider's own "
            "limit is used up. Run the same command again after it resets to resume.",
            file=sys.stderr,
        )
        return BATCH_BUDGET_STOPPED
    return BATCH_COMPLETE if result.complete else BATCH_INCOMPLETE


def _qa_report(audio: str, section_no: int | None) -> QAReport:
    try:
        audio_id = UUID(audio)
    except ValueError:
        path = Path(audio)
        if not path.is_file():
            raise LookupError(f"{audio} is neither an audio ID nor a file") from None
        target_s = None if section_no is None else target_duration_s(section_no)
        return qa_audio(path, target_duration_s=target_s)
    engine = database_engine()
    try:
        return check_stored_audio(
            audio_id,
            session_factory=sessionmaker(bind=engine, expire_on_commit=False),
            section_no=section_no,
        )
    finally:
        engine.dispose()


def _run_qa_command(args: argparse.Namespace) -> int:
    try:
        report = _qa_report(args.audio, args.section)
    except (AudioQAError, FileNotFoundError, LookupError) as exc:
        print(f"listening-gen: {exc}", file=sys.stderr)
        return QA_ERROR
    print("\n".join(report.lines()))
    return QA_PASS if report.status == "pass" else QA_FAIL


def _unavailable_message() -> str | None:
    if not UNAVAILABLE_NODES:
        return None
    return (
        f"listening-gen: {', '.join(UNAVAILABLE_NODES)} are not implemented yet. "
        "Nothing was generated and no LLM call was made."
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command == "reading":
        from contextlib import nullcontext
        from uuid import uuid4

        # Editable installs list only the Listening top-level modules. Load the
        # sibling Reading module from this checkout without changing Listening imports.
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            from graphs.reading_generation import build_reading_graph
            from reading_models import ReadingGenerationState

            if args.action == "batch":
                from batch_reading import command, positive_budget

                try:
                    limit = positive_budget(args.budget_usd)
                except argparse.ArgumentTypeError as exc:
                    parser.error(str(exc))
                return command(args.exam_type, args.tests, limit, args.replace_run)
            if args.action == "assemble":
                from assemble_reading import AssemblyError, assemble_reading

                try:
                    ids = section_ids(args.sections)
                except ValueError:
                    parser.error("--sections needs section UUIDs")
                engine = database_engine()
                try:
                    test_id = assemble_reading(sessionmaker(engine), ids)
                except AssemblyError as exc:
                    print("\n".join(exc.errors), file=sys.stderr)
                    return 1
                finally:
                    engine.dispose()
                print(f"test_id={test_id} status=draft")
                return 0
        finally:
            sys.path.pop(0)
        from langchain_core.runnables import RunnableConfig
        from langgraph.checkpoint.memory import InMemorySaver

        from listening_core.llm.fake import FakeLLMClient

        if not args.fake:
            print("Reading generation is a stub. Use --fake.")
            return 0
        persistent = bool(os.environ.get("DATABASE_URL"))
        if args.action != "section" and (not args.run_id or not persistent):
            print("Reading checkpoints require DATABASE_URL and a run ID.")
            return 0
        run_id = uuid4() if args.action == "section" else args.run_id
        config: RunnableConfig = {"configurable": {"thread_id": f"reading:{run_id}"}}
        with (
            PostgresSaver.from_conn_string(_postgres_dsn())
            if persistent
            else nullcontext(InMemorySaver())
        ) as saver:
            if isinstance(saver, PostgresSaver):
                saver.setup()
            graph = build_reading_graph(llm=FakeLLMClient(), checkpointer=saver)
            if args.action == "section":
                state = ReadingGenerationState(exam_type=args.exam_type, section_no=args.section)
                result = graph.invoke(state, config)
            else:
                snapshot = graph.get_state(config)
                if not snapshot.values:
                    print(f"Unknown Reading run {run_id}", file=sys.stderr)
                    return 1
                result = snapshot.values
                if args.action == "resume" and snapshot.next:
                    result = graph.invoke(None, config)
            print(f"run_id={run_id} status={result['status']}")
            return 0
    if args.command == "qa":
        return _run_qa_command(args)
    sections: list[UUID] = []
    if args.command == "assemble":
        try:
            sections = section_ids(args.sections)
        except ValueError:
            parser.error("--sections needs section UUIDs")
    if args.command in {"section", "resume"} or (args.command == "batch" and not args.fake):
        message = _unavailable_message()
        if message is not None:
            print(message, file=sys.stderr)
            return 2
        problem = audio_setup_problem()
        if problem is None and args.command != "resume":  # a resumed run may have its audio
            problem = voice_setup_problem(topic_library()[1])
        if problem is not None:
            print(
                f"listening-gen: audio is not set up: {problem}. "
                "Nothing was generated and no LLM call was made.",
                file=sys.stderr,
            )
            return 2

    logging.basicConfig(format="%(levelname)s %(name)s %(message)s")
    logging.getLogger("graphs").setLevel(logging.INFO)
    logging.getLogger("asr").setLevel(logging.INFO)  # alignment coverage
    logging.getLogger("batch").setLevel(logging.INFO)
    if args.command == "batch":
        try:
            plan_batch(args.tests, fake=args.fake)  # a bad plan fails before any database work
        except ValueError as exc:
            print(f"listening-gen: {exc}", file=sys.stderr)
            return 2
    engine = database_engine()
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        if args.command == "status":
            _print_status(session_factory)
        elif args.command == "assemble":
            test_id = assemble_sections(session_factory, sections)
            print(f"test_id={test_id} status=draft")
        elif args.command == "batch":
            return _run_batch_command(args, engine, session_factory)
        else:
            _run_generation_command(args.command, args, engine, session_factory)
    except RunLockedError as exc:
        print(f"listening-gen: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
