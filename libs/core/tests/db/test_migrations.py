"""Migration round trip and model drift, on a throwaway database (never the dev database)."""

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect

from listening_core.db.base import Base

ALEMBIC_INI = "apps/api/alembic.ini"


def test_upgrade_downgrade_upgrade(scratch_url: str) -> None:
    config = Config(ALEMBIC_INI)
    engine = create_engine(scratch_url)
    try:
        command.upgrade(config, "head")
        tables = set(inspect(engine).get_table_names())
        assert set(Base.metadata.tables) <= tables

        command.downgrade(config, "base")
        assert set(inspect(engine).get_table_names()) <= {"alembic_version"}

        command.upgrade(config, "head")
        assert set(Base.metadata.tables) <= set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_models_match_migrations(scratch_url: str) -> None:
    command.upgrade(Config(ALEMBIC_INI), "head")
    engine = create_engine(scratch_url)
    try:
        with engine.connect() as connection:
            diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    finally:
        engine.dispose()
    assert diff == []
