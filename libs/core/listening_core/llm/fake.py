"""FakeLLMClient: canned structured responses for tests. Never touches the network (§10, §14).

fake = FakeLLMClient({"Explanation": Explanation(why_wrong=..., ...)})
fake = FakeLLMClient({"QuestionGroup": lambda call: build_group(call.user)})
service = FeedbackService(llm=fake)
...
assert fake.calls[0].temperature == 0.3
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from time import monotonic
from typing import Any

from pydantic import BaseModel

from listening_core.llm.client import LLMUsage, StructuredResult


@dataclass(frozen=True)
class FakeCall:
    """One recorded call, for assertions in tests."""

    schema_name: str
    model_cls: type[BaseModel]
    system: str
    user: str
    model: str
    temperature: float
    max_tokens: int


CannedValue = BaseModel | Mapping[str, Any]
CannedResponse = CannedValue | Callable[[FakeCall], CannedValue]


class FakeLLMMissingResponseError(LookupError):
    """The test did not register a response for the requested schema."""


class FakeLLMClient:
    """Drop-in replacement for ``LLMClient`` in tests.

    Responses are looked up by schema class name (``model_cls.__name__``); ``default`` is used
    when no name matches. A response may be a model instance, a dict, or a callable that
    receives the :class:`FakeCall` and returns either. The result is always validated into a
    fresh ``model_cls`` instance, so tests cannot accidentally share mutable state.
    """

    def __init__(
        self,
        responses: Mapping[str, CannedResponse] | None = None,
        *,
        default: Callable[[FakeCall], CannedValue] | None = None,
    ) -> None:
        self._responses: dict[str, CannedResponse] = dict(responses or {})
        self._default = default
        self._cache: dict[tuple[str, str, str], tuple[float, BaseModel]] = {}
        self.calls: list[FakeCall] = []
        self.usage_log: list[LLMUsage] = []

    def add(self, schema: str | type[BaseModel], response: CannedResponse) -> None:
        name = schema if isinstance(schema, str) else schema.__name__
        self._responses[name] = response

    @property
    def last_call(self) -> FakeCall:
        if not self.calls:
            raise AssertionError("FakeLLMClient was not called")
        return self.calls[-1]

    @property
    def total_cost_usd(self) -> float:
        return 0.0

    def generate_structured[T: BaseModel](
        self,
        model_cls: type[T],
        system: str,
        user: str,
        *,
        model: str,
        temperature: float,
        max_tokens: int,
        cache_key: str | None = None,
        learner_path: bool = False,
        cache_ttl: timedelta = timedelta(hours=24),
    ) -> T:
        key = (model, model_cls.__name__, cache_key or "")
        if (
            cache_key
            and cache_ttl.total_seconds() > 0
            and key in self._cache
            and self._cache[key][0] > monotonic()
        ):
            return model_cls.model_validate(self._cache[key][1].model_dump())
        value = self.generate_structured_with_usage(
            model_cls, system, user, model=model, temperature=temperature, max_tokens=max_tokens
        ).value
        if cache_key and cache_ttl.total_seconds() > 0:
            self._cache[key] = (monotonic() + cache_ttl.total_seconds(), value)
        return value

    def generate_structured_with_usage[T: BaseModel](
        self,
        model_cls: type[T],
        system: str,
        user: str,
        *,
        model: str,
        temperature: float,
        max_tokens: int,
    ) -> StructuredResult[T]:
        call = FakeCall(
            schema_name=model_cls.__name__,
            model_cls=model_cls,
            system=system,
            user=user,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        self.calls.append(call)

        response = self._responses.get(call.schema_name, self._default)
        if response is None:
            registered = ", ".join(sorted(self._responses)) or "none"
            raise FakeLLMMissingResponseError(
                f"FakeLLMClient has no canned response for schema {call.schema_name!r} "
                f"(registered: {registered})"
            )
        canned = response(call) if callable(response) else response
        if isinstance(canned, BaseModel):
            canned = canned.model_dump(mode="json")
        value = model_cls.model_validate(canned)

        usage = LLMUsage(
            schema_name=call.schema_name,
            model=model,
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
            request_ids=(),
            provider_calls=0,
            repaired=False,
        )
        self.usage_log.append(usage)
        return StructuredResult(value=value, usage=usage)
