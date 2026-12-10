from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy import text

from listening_core.db.session import database_engine


@pytest.fixture
def scratch_url(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    admin = database_engine().execution_options(isolation_level="AUTOCOMMIT")
    name = f"migration_{uuid4().hex}"
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    rendered = admin.url.set(database=name).render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", rendered)
    try:
        yield rendered
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()
