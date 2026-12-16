"""Command-line entry point for the Listening generation pipeline."""

import argparse
import logging
import os
import sys
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING
from uuid import UUID

from assemble import assemble_sections
from graphs.generation import (
    UNAVAILABLE_NODES,
    GenerationState,
    RunLockedError,
    build_generation_graph,
    resume_generation,
    run_generation,
)
from langgraph.checkpoint.postgres import PostgresSaver
from sqlalchemy import Engine, desc, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from listening_core.config import load_llm_settings
from listening_core.db.models import GenerationRun, Section
from listening_core.db.session import database_engine
from listening_core.llm.client import create_llm_client

if TYPE_CHECKING:
    from validate_solver import solver_model
else:
    from nodes.validate_solver import solver_model


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="listening-gen")
    commands = parser.add_subparsers(dest="command", required=True)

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
    return parser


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
    llm = create_llm_client(settings)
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


def _unavailable_message() -> str | None:
    if not UNAVAILABLE_NODES:
        return None
    return (
        f"listening-gen: {', '.join(UNAVAILABLE_NODES)} are not available until L-08 is "
        "merged. Nothing was generated and no LLM call was made."
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    sections: list[UUID] = []
    if args.command == "assemble":
        try:
            sections = section_ids(args.sections)
        except ValueError:
            parser.error("--sections needs section UUIDs")
    if args.command in {"section", "resume"}:
        message = _unavailable_message()
        if message is not None:
            print(message, file=sys.stderr)
            return 2

    logging.basicConfig(format="%(levelname)s %(name)s %(message)s")
    logging.getLogger("graphs").setLevel(logging.INFO)
    engine = database_engine()
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        if args.command == "status":
            _print_status(session_factory)
        elif args.command == "assemble":
            test_id = assemble_sections(session_factory, sections)
            print(f"test_id={test_id} status=draft")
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
