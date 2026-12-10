import os

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url


def database_engine() -> Engine:
    url = make_url(os.environ["DATABASE_URL"])
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    return create_engine(url, pool_pre_ping=True)
