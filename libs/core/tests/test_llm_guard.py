from datetime import timedelta
from unittest.mock import Mock

import pytest
from pydantic import BaseModel

from listening_core.llm.budget import BudgetExceededError, DailyBudget
from listening_core.llm.cache import ResultCache, cache_key


class Example(BaseModel):
    value: int


def test_cache_hit_reuses_validated_result() -> None:
    db = Mock()
    db.fetchone.return_value = ({"value": 2},)
    producer = Mock()
    assert ResultCache(db).get_or_set(
        "key", producer, timedelta(seconds=1), schema=Example, model="test"
    ) == Example(value=2)
    producer.assert_not_called()
    assert cache_key("a", "1", {"b": 1, "a": 2}) == cache_key("a", "1", {"a": 2, "b": 1})


def test_budget_blocks_at_ceiling(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_DAILY_BUDGET_USD", "1")
    budget = DailyBudget()
    budget.check()
    budget.record(1)
    with pytest.raises(BudgetExceededError):
        budget.check()
