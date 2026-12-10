"""Offline generators propagate BudgetExceededError. Learner feedback and tips catch it
and return the deterministic §11 fallback. Counters cover calls in this process.
"""

import os
from datetime import UTC, datetime
from decimal import Decimal
from threading import Lock


class BudgetExceededError(RuntimeError):
    pass


class DailyBudget:
    def __init__(self) -> None:
        self.lock = Lock()
        self.day = datetime.now(UTC).date()
        self.spent = Decimal(0)

    def _rollover(self) -> None:
        day = datetime.now(UTC).date()
        if day != self.day:
            self.day = day
            self.spent = Decimal(0)

    def check(self) -> None:
        limit = os.environ.get("LLM_DAILY_BUDGET_USD")
        if not limit:
            return
        with self.lock:
            self._rollover()
            if self.spent >= Decimal(limit):
                raise BudgetExceededError("daily LLM budget exhausted")

    def record(self, cost: float | None) -> None:
        with self.lock:
            self._rollover()
            self.spent += Decimal(str(cost or 0))


daily_budget = DailyBudget()
