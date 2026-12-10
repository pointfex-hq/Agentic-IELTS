import inspect
import os
from datetime import timedelta
from decimal import Decimal
from unittest.mock import Mock
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from pydantic import BaseModel

from listening_core.config import ModelPrice
from listening_core.llm.budget import BudgetExceededError, LearnerFallbackError, reserve
from listening_core.llm.cache import ResultCache
from listening_core.llm.client import LLMClient
from listening_core.llm.fake import FakeLLMClient


class Example(BaseModel):
    value: int


def test_cache_miss_hit_expiry(monkeypatch: pytest.MonkeyPatch, scratch_url: str) -> None:
    monkeypatch.setenv("DATABASE_URL", scratch_url.replace("postgresql+psycopg:", "postgresql:"))
    command.upgrade(Config("apps/api/alembic.ini"), "head")
    producer = Mock(return_value=Example(value=1))
    key = str(uuid4())
    model = str(uuid4())

    def cached() -> Example:
        return ResultCache().get_or_set(
            key, producer, timedelta(hours=1), schema=Example, model=model
        )

    assert cached() == cached()
    producer.assert_called_once()
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        db.execute("UPDATE llm_cache SET expires_at=now() WHERE model=%s", (model,))
    cached()
    assert producer.call_count == 2


def test_zero_budget_and_fake_signature(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_DAILY_BUDGET_USD", "0")
    client = LLMClient(Mock(), prices={})
    for learner, error in [(True, LearnerFallbackError), (False, BudgetExceededError)]:
        with pytest.raises(error):
            client.generate_structured(
                Example,
                "sys",
                "hi",
                model="test",
                temperature=0,
                max_tokens=10,
                learner_path=learner,
            )
    real_params = inspect.signature(LLMClient.generate_structured).parameters
    fake_params = inspect.signature(FakeLLMClient.generate_structured).parameters
    assert [(p.name, p.kind, p.default) for p in real_params.values()] == [
        (p.name, p.kind, p.default) for p in fake_params.values()
    ]
    fake = FakeLLMClient({"Example": {"value": 1}})
    assert (
        fake.generate_structured(
            Example, "", "", model="test", temperature=0, max_tokens=10, cache_key="x"
        ).value
        == 1
    )


def test_daily_shared_reservation(monkeypatch: pytest.MonkeyPatch, scratch_url: str) -> None:
    monkeypatch.setenv("DATABASE_URL", scratch_url.replace("postgresql+psycopg:", "postgresql:"))
    command.upgrade(Config("apps/api/alembic.ini"), "head")
    monkeypatch.setenv("LLM_DAILY_BUDGET_USD", "1")
    price = ModelPrice(input_per_mtok=1, output_per_mtok=1)
    reservation = reserve(price, 500000, 500000)
    assert reservation and reservation.amount == Decimal("1")
    with pytest.raises(BudgetExceededError):
        reserve(price, 1, 1)
    reservation.settle(0.4)
    assert reserve(price, 1000, 1)


def test_client_uses_cache_key_without_setup(
    monkeypatch: pytest.MonkeyPatch, scratch_url: str
) -> None:
    monkeypatch.setenv("DATABASE_URL", scratch_url.replace("postgresql+psycopg:", "postgresql:"))
    from listening_core.llm.client import ProviderResponse

    command.upgrade(Config("apps/api/alembic.ini"), "head")
    monkeypatch.delenv("LLM_DAILY_BUDGET_USD", raising=False)
    provider = Mock()
    provider.complete.return_value = ProviderResponse('{"value":2}', 1, 1, "fixture", "test")
    key = str(uuid4())
    for _ in range(2):
        client = LLMClient(provider, prices={})
        assert (
            client.generate_structured(
                Example, "", "", model="test", temperature=0, max_tokens=10, cache_key=key
            ).value
            == 2
        )
    provider.complete.assert_called_once()


def test_invalid_repair_uses_learner_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    from listening_core.llm.client import LLMOutputError, ProviderResponse

    monkeypatch.delenv("LLM_DAILY_BUDGET_USD", raising=False)
    for learner, error in ((True, LearnerFallbackError), (False, LLMOutputError)):
        provider = Mock()
        provider.complete.return_value = ProviderResponse('{"nope":1}', 1, 1, None, "test")
        with pytest.raises(error):
            LLMClient(provider, prices={}).generate_structured(
                Example, "", "", model="test", temperature=0, max_tokens=10, learner_path=learner
            )
        assert provider.complete.call_count == 2
