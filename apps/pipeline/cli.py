"""Command-line entry point for the Listening generation pipeline."""

import argparse
import os
from collections.abc import Sequence
from typing import TYPE_CHECKING
from uuid import UUID

from assemble import assemble_sections
from graphs.generation import (
    GenerationState,
    build_generation_graph,
    resume_generation,
    run_generation,
)
from langgraph.checkpoint.postgres import PostgresSaver
from sqlalchemy import desc, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from listening_core.config import load_llm_settings
from listening_core.db.models import GenerationRun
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
    assemble.add_argument("--sections", type=UUID, nargs="+", required=True)

    commands.add_parser("status", help="list generation runs")
    return parser


def _postgres_dsn() -> str:
    url = make_url(os.environ["DATABASE_URL"])
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


def _print_status(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as session:
        runs = session.scalars(select(GenerationRun).order_by(desc(GenerationRun.created_at))).all()
    if not runs:
        print("No generation runs.")
        return
    for run in runs:
        print(
            f"{run.id} section={run.section_no} status={run.status} "
            f"retries={run.retries} cost_usd={run.cost_usd}"
        )


def _run_generation_command(
    command: str,
    args: argparse.Namespace,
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
            run_id, state = run_generation(graph, initial, session_factory)
        else:
            run_id = args.run_id
            state = resume_generation(graph, run_id, session_factory)
    print(f"run_id={run_id} status={state.status} retries={state.retry_count}")


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    engine = database_engine()
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        if args.command == "status":
            _print_status(session_factory)
        elif args.command == "assemble":
            test_id = assemble_sections(session_factory, args.sections)
            print(f"test_id={test_id} status=draft")
        else:
            _run_generation_command(args.command, args, session_factory)
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
