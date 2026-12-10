"""Structured output cache. Supply a PostgreSQL cursor inside a transaction."""

import hashlib
import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any, Protocol

from pydantic import BaseModel


def cache_key(model: str, version: str, inputs: object) -> str:
    canonical = json.dumps(
        [model, version, inputs],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


class CacheCursor(Protocol):
    def execute(self, sql: str, params: tuple[object, ...]) -> object: ...
    def fetchone(self) -> tuple[Any, ...] | None: ...


class ResultCache:
    def __init__(self, db: CacheCursor) -> None:
        self.db = db

    def get_or_set[T: BaseModel](
        self, key: str, producer: Callable[[], T], ttl: timedelta, *, schema: type[T], model: str
    ) -> T:
        if ttl <= timedelta(0):
            return producer()
        self.db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (key,))
        self.db.execute("SELECT response FROM llm_cache WHERE key=%s AND expires_at>now()", (key,))
        row = self.db.fetchone()
        if row is not None:
            return schema.model_validate(row[0])
        value = producer()
        self.db.execute(
            """INSERT INTO llm_cache(key,response,model,expires_at)
            VALUES (%s,%s::jsonb,%s,now()+%s) ON CONFLICT (key) DO UPDATE
            SET response=excluded.response,model=excluded.model,expires_at=excluded.expires_at""",
            (key, value.model_dump_json(), model, ttl),
        )
        return value
