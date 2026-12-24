"""Migration round trip and model drift, on a throwaway database (never the dev database)."""

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError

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


def test_upgrade_0003_to_0004_preserves_listening_data_and_downgrades(scratch_url: str) -> None:
    """Existing Listening rows survive 0003 -> 0004 -> 0003 -> 0004 with module='listening'."""
    config = Config(ALEMBIC_INI)
    engine = create_engine(scratch_url)
    try:
        command.upgrade(config, "0003")
        with engine.begin() as conn:
            user_id = conn.execute(
                text(
                    "INSERT INTO users(email,password_hash,display_name,role) "
                    "VALUES ('m0004@example.test','hash','Learner','learner') RETURNING id"
                )
            ).scalar_one()
            audio_id = conn.execute(
                text(
                    "INSERT INTO audios(storage_key,duration_s,source,speakers,qa_status) "
                    "VALUES ('a/1.mp3',60.0,'tts','[]','pass') RETURNING id"
                )
            ).scalar_one()
            test_id = conn.execute(
                text(
                    "INSERT INTO tests(title,status,blueprint) "
                    "VALUES ('Listening 1','published','{}') RETURNING id"
                )
            ).scalar_one()
            section_id = conn.execute(
                text(
                    "INSERT INTO sections(test_id,section_no,audio_id,instructions) "
                    "VALUES (:t,1,:a,'Listen') RETURNING id"
                ),
                {"t": test_id, "a": audio_id},
            ).scalar_one()
            attempt_id = conn.execute(
                text(
                    "INSERT INTO attempts(user_id,test_id,mode,section_nos,status,started_at) "
                    "VALUES (:u,:t,'exam','{1,2,3,4}','in_progress',now()) RETURNING id"
                ),
                {"u": user_id, "t": test_id},
            ).scalar_one()
            run_id = conn.execute(
                text(
                    "INSERT INTO generation_runs(section_no,topic,state,status,retries,cost_usd,"
                    "test_id) VALUES (1,'hotel','{}','done',0,0.01,:t) RETURNING id"
                ),
                {"t": test_id},
            ).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO user_type_stats(user_id,question_type,attempted,correct) "
                    "VALUES (:u,'mcq_single',10,8)"
                ),
                {"u": user_id},
            )
            conn.execute(
                text(
                    "INSERT INTO user_error_stats(user_id,error_tag,count) VALUES (:u,'spelling',3)"
                ),
                {"u": user_id},
            )

        command.upgrade(config, "0004")
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT module, exam_type FROM tests WHERE id=:t"), {"t": test_id}
            ).one()
            assert (row.module, row.exam_type) == ("listening", None)
            sec = conn.execute(
                text("SELECT audio_id, passage_id FROM sections WHERE id=:s"), {"s": section_id}
            ).one()
            assert sec.audio_id == audio_id and sec.passage_id is None
            assert (
                conn.execute(
                    text("SELECT id FROM attempts WHERE id=:a"), {"a": attempt_id}
                ).scalar_one()
                == attempt_id
            )
            assert (
                conn.execute(
                    text("SELECT module FROM generation_runs WHERE id=:r"), {"r": run_id}
                ).scalar_one()
                == "listening"
            )
            assert (
                conn.execute(
                    text("SELECT module FROM user_type_stats WHERE user_id=:u"), {"u": user_id}
                ).scalar_one()
                == "listening"
            )
            assert (
                conn.execute(
                    text("SELECT module FROM user_error_stats WHERE user_id=:u"), {"u": user_id}
                ).scalar_one()
                == "listening"
            )

        command.downgrade(config, "0003")
        assert "passages" not in set(inspect(engine).get_table_names())
        command.upgrade(config, "0004")
        assert "passages" in set(inspect(engine).get_table_names())
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT module FROM tests WHERE id=:t"), {"t": test_id}
                ).scalar_one()
                == "listening"
            )
    finally:
        engine.dispose()


def test_downgrade_0004_refuses_when_reading_data_exists(scratch_url: str) -> None:
    """Downgrading 0004 refuses while Reading rows exist so tests never corrupt into Listening."""
    config = Config(ALEMBIC_INI)
    engine = create_engine(scratch_url)
    try:
        command.upgrade(config, "0004")
        with engine.begin() as conn:
            listening_test_id = conn.execute(
                text(
                    "INSERT INTO tests(title,status,module,exam_type,blueprint) "
                    "VALUES ('Listening Keep','published','listening',NULL,'{}') RETURNING id"
                )
            ).scalar_one()
            reading_test_id = conn.execute(
                text(
                    "INSERT INTO tests(title,status,module,exam_type,blueprint) "
                    "VALUES ('Reading Block','published','reading','academic','{}') RETURNING id"
                )
            ).scalar_one()
            passage_id = conn.execute(
                text(
                    "INSERT INTO passages(exam_type,section_no,title,topic,texts,word_count,"
                    "difficulty,status) VALUES ('academic',1,'Passage 1','history',"
                    "CAST(:texts AS jsonb),750,3,'approved') RETURNING id"
                ),
                {"texts": '[{"heading":null,"paragraphs":[{"label":"A","text":"Text."}]}]'},
            ).scalar_one()
            section_id = conn.execute(
                text(
                    "INSERT INTO sections(test_id,section_no,passage_id,instructions) "
                    "VALUES (:t,1,:p,'Read') RETURNING id"
                ),
                {"t": reading_test_id, "p": passage_id},
            ).scalar_one()

        with pytest.raises(DBAPIError, match="Cannot downgrade migration 0004"):
            command.downgrade(config, "0003")

        # Failed downgrade leaves Reading rows completely intact.
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT module FROM tests WHERE id=:t"), {"t": reading_test_id}
                ).scalar_one()
                == "reading"
            )
            assert (
                conn.execute(
                    text("SELECT passage_id FROM sections WHERE id=:s"), {"s": section_id}
                ).scalar_one()
                == passage_id
            )

        # Once Reading rows are explicitly removed, downgrade succeeds and preserves Listening.
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM sections WHERE id=:s"), {"s": section_id})
            conn.execute(text("DELETE FROM tests WHERE id=:t"), {"t": reading_test_id})
            conn.execute(text("DELETE FROM passages WHERE id=:p"), {"p": passage_id})

        command.downgrade(config, "0003")
        with engine.connect() as conn:
            remaining = conn.execute(text("SELECT id FROM tests")).scalars().all()
            assert remaining == [listening_test_id]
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
