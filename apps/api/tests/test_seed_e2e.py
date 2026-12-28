"""The Playwright seed (``scripts/seed_e2e.py``) on real PostgreSQL, rolled back afterwards."""

from psycopg.rows import dict_row
from seed_e2e import READING_TEST_ID, seed_reading
from sqlalchemy.orm import Session

from app.services.admin_questions import publish_test
from listening_core.db.session import database_engine


def test_reading_seed_is_repeatable_and_publishable(migrated: None) -> None:
    engine = database_engine()
    try:
        with Session(engine) as session:
            assert seed_reading(session) == seed_reading(session) == READING_TEST_ID
            driver = session.connection().connection.driver_connection
            assert driver is not None
            with driver.cursor(row_factory=dict_row) as db:
                # The seed sets the status itself, so ask the real publish rules as well.
                db.execute("UPDATE tests SET status = 'draft' WHERE id = %s", (READING_TEST_ID,))
                published = publish_test(db, READING_TEST_ID)
            session.rollback()
    finally:
        engine.dispose()

    assert (published.questions, published.approved) == (40, 40)
