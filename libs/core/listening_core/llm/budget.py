"""Shared budget reservations for all provider calls, including repairs and retries."""

import os
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

import psycopg

from listening_core.config import ModelPrice, daily_budget_usd


class BudgetExceededError(RuntimeError):
    """Offline jobs stop generating when no budget is available."""


class LearnerFallbackError(RuntimeError):
    """Use deterministic feedback or recommendation text for this learner."""


@dataclass(frozen=True)
class Reservation:
    day: date
    amount: Decimal

    def settle(self, actual: float) -> None:
        with psycopg.connect(os.environ["DATABASE_URL"]) as db:
            db.execute(
                "UPDATE llm_daily_spend SET usd=usd-%s+%s,updated_at=now() WHERE day=%s",
                (self.amount, Decimal(str(actual)), self.day),
            )


def reserve(price: ModelPrice | None, input_bound: int, max_tokens: int) -> Reservation | None:
    limit = daily_budget_usd()
    if max_tokens < 1 or input_bound < 0:
        raise ValueError("token bounds must be positive")
    if limit is None:
        return None
    if not price or limit == 0:
        raise BudgetExceededError("No budget or price configured for this model")
    amount = (
        Decimal(str(price.input_per_mtok)) * input_bound
        + Decimal(str(price.output_per_mtok)) * max_tokens
    ) / 1_000_000
    day = datetime.now(UTC).date()
    if amount > limit:
        raise BudgetExceededError("Request exceeds daily LLM budget")
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        row = db.execute(
            """INSERT INTO llm_daily_spend(day,usd) VALUES (%s,%s)
            ON CONFLICT(day) DO UPDATE SET usd=llm_daily_spend.usd+excluded.usd,updated_at=now()
            WHERE llm_daily_spend.usd+excluded.usd<=%s RETURNING day""",
            (day, amount, limit),
        ).fetchone()
        if not row:
            raise BudgetExceededError("Daily LLM budget exhausted")
    return Reservation(day, amount)
