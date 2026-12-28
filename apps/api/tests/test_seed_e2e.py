"""The Playwright seed (``scripts/seed_e2e.py``) on real PostgreSQL, rolled back afterwards."""

from importlib import import_module

from psycopg.rows import dict_row
from sqlalchemy.orm import Session

from app.services.admin_questions import publish_test
from listening_core.db.session import database_engine


def test_reading_seed_is_repeatable_and_publishable(migrated: None) -> None:
    seed = import_module("seed_e2e")  # scripts/ is on the test path but not a typed package
    test_id = seed.READING_TEST_ID
    engine = database_engine()
    try:
        with Session(engine) as session:
            assert seed.seed_reading(session) == seed.seed_reading(session) == test_id
            driver = session.connection().connection.driver_connection
            assert driver is not None
            with driver.cursor(row_factory=dict_row) as db:
                # The seed sets the status itself, so ask the real publish rules as well.
                db.execute("UPDATE tests SET status = 'draft' WHERE id = %s", (test_id,))
                published = publish_test(db, test_id)
            session.rollback()
    finally:
        engine.dispose()

    assert (published.questions, published.approved) == (40, 40)
