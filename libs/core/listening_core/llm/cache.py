"""Structured output cache. Supply a PostgreSQL cursor inside a transaction."""

import hashlib
import json
import os
from collections.abc import Callable
from datetime import timedelta

import psycopg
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


class ResultCache:
    def get_or_set[T: BaseModel](
        self, key: str, producer: Callable[[], T], ttl: timedelta, *, schema: type[T], model: str
    ) -> T:
        if ttl <= timedelta(0):
            return producer()
        key = cache_key(model, key, schema.model_json_schema())
        with psycopg.connect(os.environ["DATABASE_URL"]) as db:
            hit = db.execute(
                "SELECT response FROM llm_cache WHERE key=%s AND expires_at>now()", (key,)
            ).fetchone()
        if hit is not None:
            return schema.model_validate(hit[0])
        value = producer()
        with psycopg.connect(os.environ["DATABASE_URL"]) as db:
            db.execute(
                """INSERT INTO llm_cache(key,response,model,expires_at)
                VALUES (%s,%s::jsonb,%s,now()+%s) ON CONFLICT(key) DO UPDATE
                SET response=excluded.response,model=excluded.model,
                    expires_at=excluded.expires_at""",
                (key, value.model_dump_json(), model, ttl),
            )
        return value
