from alembic import context

from listening_core.db import models  # noqa: F401
from listening_core.db.base import Base as ModelBase
from listening_core.db.session import database_engine

engine = database_engine()
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=ModelBase.metadata)
    with context.begin_transaction():
        context.run_migrations()
