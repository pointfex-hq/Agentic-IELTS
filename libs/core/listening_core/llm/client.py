"""The one LLM wrapper every module uses (MASTER_CONTEXT §10, L-50).

    client = create_llm_client()                       # provider from LLM_PROVIDER
    script = client.generate_structured(Script, system, user,
                                        model=settings.model_generator,
                                        temperature=0.8, max_tokens=4000)

* Structured output: the reply must validate against the Pydantic class. On a validation
  failure the client asks once more with the errors (repair retry), then raises
  ``LLMOutputError``.
* Transient provider errors (rate limit, 5xx, timeouts) are retried once with backoff.
  Offline jobs retry more often, but stop when the provider asks for a long wait.
* Every call records token counts and an estimated cost (prices come from config).
* Prompts are never logged: they can contain learner free text (§10, §13).

Cache, budget and rate limits are added on top of this in L-33. Tests use ``FakeLLMClient``.
"""

import logging
import re
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import httpx
import psycopg
from pydantic import BaseModel, SecretStr, ValidationError

from listening_core.config import LangfuseSettings, LLMSettings, ModelPrice, load_llm_settings
from listening_core.llm.budget import BudgetExceededError, LearnerFallbackError, reserve
from listening_core.llm.cache import ResultCache
from listening_core.llm.structured import (
    LLMOutputError,
    describe_validation_error,
    parse_structured,
    repair_prompt,
    schema_instructions,
    truncate_for_echo,
)

logger = logging.getLogger("listening_core.llm")

Message = Mapping[str, str]  # {"role": "system" | "user" | "assistant", "content": "..."}

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
MAX_RETRY_WAIT_S = 30.0
_ACCOUNT_ID = re.compile(r"\borg_\w+")
REASONING_MODEL_PREFIX = "openai/gpt-oss"  # the Groq models that accept reasoning_effort
TRANSIENT_STATUS = frozenset({429, 500, 502, 503, 504})


# --------------------------------------------------------------------------- errors


class ProviderError(Exception):
    """The provider rejected the request (bad request, auth, ...). Not retried."""


class TransientProviderError(ProviderError):
    """Rate limit, server error, timeout or connection problem. Retried once."""

    def __init__(self, message: str, retry_after_s: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s


class ProviderLimitError(TransientProviderError):
    """The provider asks an offline job to wait too long, as for a used-up daily limit."""


@dataclass(frozen=True)
class RetryPolicy:
    """How to treat transient provider errors. The default suits a waiting learner."""

    max_retries: int = 1
    max_wait_s: float = MAX_RETRY_WAIT_S
    stop_on_longer_wait: bool = False  # True: raise ProviderLimitError instead of waiting less


# Nobody waits for an offline job, so it sits out per-minute limits.
OFFLINE_RETRIES = RetryPolicy(max_retries=6, max_wait_s=70.0, stop_on_longer_wait=True)


# --------------------------------------------------------------------------- provider


@dataclass(frozen=True)
class ProviderResponse:
    text: str
    input_tokens: int
    output_tokens: int
    request_id: str | None
    model: str


class Provider(Protocol):
    """A chat-completion backend. Add a class with this shape to support a new provider."""

    name: str

    def complete(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> ProviderResponse: ...


class GroqProvider:
    """Groq chat completions (OpenAI-compatible API) over HTTPS."""

    name = "groq"

    def __init__(
        self,
        api_key: SecretStr,
        *,
        timeout_s: float = 30.0,
        reasoning_effort: Mapping[str, str] | None = None,
        base_url: str = GROQ_BASE_URL,
        http_client: httpx.Client | None = None,
    ) -> None:
        if not api_key.get_secret_value():
            raise ValueError("LLM_API_KEY is not set")
        self._api_key = api_key
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._http = http_client or httpx.Client(timeout=timeout_s)
        self._timeout_s = timeout_s
        self._reasoning_effort = dict(reasoning_effort or {})

    def complete(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> ProviderResponse:
        body: dict[str, Any] = {
            "model": model,
            "messages": [dict(m) for m in messages],
            "temperature": temperature,
            "max_completion_tokens": max_tokens,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if model in self._reasoning_effort:
            body["reasoning_effort"] = self._reasoning_effort[model]
        headers = {"Authorization": f"Bearer {self._api_key.get_secret_value()}"}
        try:
            response = self._http.post(
                self._url, json=body, headers=headers, timeout=self._timeout_s
            )
        except httpx.TimeoutException as exc:
            raise TransientProviderError(f"groq request timed out: {type(exc).__name__}") from exc
        except httpx.TransportError as exc:
            raise TransientProviderError(f"groq connection error: {type(exc).__name__}") from exc

        if response.status_code in TRANSIENT_STATUS:
            # The message says which limit was hit. It also names the account: leave that out.
            reason = _ACCOUNT_ID.sub("org_…", _error_message(response))
            raise TransientProviderError(
                f"groq returned HTTP {response.status_code}: {reason}",
                retry_after_s=_retry_after(response),
            )
        rejected = _rejected_json(response)
        if rejected is not None:
            # The model wrote broken or cut-off JSON. Hand it back as invalid output, so the
            # caller's repair retry applies. Groq reports no usage: count the upper bound.
            return ProviderResponse(
                text=rejected,
                input_tokens=sum(len(m["content"]) for m in messages) // 4,
                output_tokens=max_tokens,
                request_id=response.headers.get("x-request-id"),
                model=model,
            )
        if response.status_code >= 400:
            raise ProviderError(
                f"groq returned HTTP {response.status_code}: {_error_message(response)}"
            )
        try:
            data = response.json()
            content = data["choices"][0]["message"].get("content") or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError("groq returned an unexpected response body") from exc
        usage = data.get("usage") or {}
        request_id = (
            (data.get("x_groq") or {}).get("id")
            or data.get("id")
            or response.headers.get("x-request-id")
        )
        return ProviderResponse(
            text=content,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            request_id=request_id,
            model=str(data.get("model") or model),
        )


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return float(response.headers["retry-after"])
    except (KeyError, ValueError):
        return None


def _rejected_json(response: httpx.Response) -> str | None:
    """The model's output when Groq refused it as invalid JSON, else None."""
    if response.status_code != 400:
        return None
    try:
        error = response.json()["error"]
        if error.get("code") != "json_validate_failed":
            return None
        return str(error.get("failed_generation") or "")
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def _error_message(response: httpx.Response) -> str:
    try:
        message = str(response.json()["error"]["message"])
    except (ValueError, KeyError, TypeError):
        message = "no error message"
    return message[:300]


# --------------------------------------------------------------------------- accounting


@dataclass(frozen=True)
class LLMUsage:
    """Token counts and estimated cost of one ``generate_structured`` call (all attempts)."""

    schema_name: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float | None  # None when the model has no entry in the price table
    request_ids: tuple[str, ...]
    provider_calls: int
    repaired: bool


@dataclass(frozen=True)
class StructuredResult[T: BaseModel]:
    value: T
    usage: LLMUsage


def estimate_cost(
    prices: Mapping[str, ModelPrice], model: str, input_tokens: int, output_tokens: int
) -> float | None:
    price = prices.get(model)
    if price is None:
        return None
    return (input_tokens * price.input_per_mtok + output_tokens * price.output_per_mtok) / 1_000_000


# --------------------------------------------------------------------------- tracing


@dataclass(frozen=True)
class TraceRecord:
    name: str
    model: str
    messages: Sequence[Message]
    output: str
    usage: LLMUsage
    started_at: datetime
    ended_at: datetime
    error: str | None = None


class Tracer(Protocol):
    def record(self, trace: TraceRecord) -> None: ...


class NoopTracer:
    def record(self, trace: TraceRecord) -> None:
        return None


class LangfuseTracer:
    """Sends one generation event per call to the Langfuse ingestion API. Best effort:
    tracing problems are logged as warnings and never fail the LLM call."""

    def __init__(self, settings: LangfuseSettings, http_client: httpx.Client | None = None) -> None:
        self._url = settings.host.rstrip("/") + "/api/public/ingestion"
        self._auth = (
            settings.public_key.get_secret_value(),
            settings.secret_key.get_secret_value(),
        )
        self._http = http_client or httpx.Client(timeout=5.0)

    def record(self, trace: TraceRecord) -> None:
        generation_id = str(uuid.uuid4())
        event = {
            "id": str(uuid.uuid4()),
            "timestamp": _iso(trace.ended_at),
            "type": "generation-create",
            "body": {
                "id": generation_id,
                "name": trace.name,
                "model": trace.model,
                "input": [dict(m) for m in trace.messages],
                "output": trace.output,
                "startTime": _iso(trace.started_at),
                "endTime": _iso(trace.ended_at),
                "usage": {
                    "input": trace.usage.input_tokens,
                    "output": trace.usage.output_tokens,
                    "unit": "TOKENS",
                },
                "level": "ERROR" if trace.error else "DEFAULT",
                "statusMessage": trace.error,
                "metadata": {
                    "request_ids": list(trace.usage.request_ids),
                    "repaired": trace.usage.repaired,
                    "cost_usd": trace.usage.cost_usd,
                },
            },
        }
        try:
            response = self._http.post(self._url, json={"batch": [event]}, auth=self._auth)
            if response.status_code >= 400:
                logger.warning("langfuse ingestion returned HTTP %s", response.status_code)
        except httpx.HTTPError as exc:
            logger.warning("langfuse ingestion failed: %s", type(exc).__name__)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


# --------------------------------------------------------------------------- client


class StructuredLLM(Protocol):
    """What callers depend on. Both LLMClient and FakeLLMClient satisfy it."""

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
    ) -> T: ...


class LLMClient:
    def __init__(
        self,
        provider: Provider,
        *,
        prices: Mapping[str, ModelPrice],
        tracer: Tracer | None = None,
        backoff_s: float = 1.0,
        sleep: Callable[[float], None] = time.sleep,
        retries: RetryPolicy | None = None,
    ) -> None:
        self.provider = provider
        self.retries = retries or RetryPolicy()
        self.prices = prices
        self.tracer: Tracer = tracer or NoopTracer()
        self.backoff_s = backoff_s
        self._sleep = sleep
        self.usage_log: list[LLMUsage] = []

    @property
    def total_cost_usd(self) -> float:
        """Sum of known costs recorded by this client (calls with unknown price count as 0)."""
        return sum(u.cost_usd or 0.0 for u in self.usage_log)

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
        def produce() -> T:
            try:
                return self.generate_structured_with_usage(
                    model_cls,
                    system,
                    user,
                    model=model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                ).value
            except (BudgetExceededError, TransientProviderError, LLMOutputError) as exc:
                if learner_path:
                    raise LearnerFallbackError("Use the deterministic fallback") from exc
                raise

        if cache_key is None:
            return produce()
        return ResultCache().get_or_set(
            cache_key, produce, cache_ttl, schema=model_cls, model=model
        )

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
        """Like ``generate_structured`` but also returns the token/cost record."""
        if not model:
            raise ValueError("model is required (set LLM_MODEL_* in the environment)")
        schema_name = model_cls.__name__
        messages: list[Message] = [
            {"role": "system", "content": f"{system}\n\n{schema_instructions(model_cls)}"},
            {"role": "user", "content": user},
        ]
        logger.debug(
            "llm request schema=%s model=%s system_chars=%d user_chars=%d",
            schema_name,
            model,
            len(system),
            len(user),
        )
        started = datetime.now(UTC)
        responses: list[ProviderResponse] = []

        def call(msgs: list[Message]) -> ProviderResponse:
            response = self._complete_with_retry(
                msgs, model=model, temperature=temperature, max_tokens=max_tokens
            )
            responses.append(response)
            return response

        first = call(messages)
        try:
            value = parse_structured(model_cls, first.text)
            final_messages, final_text = messages, first.text
        except ValidationError as first_error:
            errors = describe_validation_error(first_error)
            logger.warning(
                "llm output invalid, repairing schema=%s model=%s request_id=%s",
                schema_name,
                model,
                first.request_id,
            )
            final_messages = [
                *messages,
                {"role": "assistant", "content": truncate_for_echo(first.text)},
                {"role": "user", "content": repair_prompt(errors)},
            ]
            second = call(final_messages)
            final_text = second.text
            try:
                value = parse_structured(model_cls, second.text)
            except ValidationError as second_error:
                usage = self._record(schema_name, model, responses)
                failure = LLMOutputError(
                    schema_name, describe_validation_error(second_error), second.text
                )
                self._trace(schema_name, model, final_messages, final_text, usage, started, failure)
                raise failure from second_error

        usage = self._record(schema_name, model, responses)
        self._trace(schema_name, model, final_messages, final_text, usage, started, None)
        return StructuredResult(value=value, usage=usage)

    def _complete_with_retry(
        self, messages: Sequence[Message], *, model: str, temperature: float, max_tokens: int
    ) -> ProviderResponse:
        def attempt() -> ProviderResponse:
            # Reserve a conservative byte-based input estimate including chat framing.
            bound = sum(32 + len(msg["content"].encode()) for msg in messages) + 32
            reservation = reserve(self.prices.get(model), bound, max_tokens)
            response = self.provider.complete(
                messages,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
                json_mode=True,
            )

            if reservation:
                cost = estimate_cost(
                    self.prices, model, response.input_tokens, response.output_tokens
                )
                if cost is None:
                    raise RuntimeError("Reserved request has no configured price")
                try:
                    reservation.settle(cost)
                except psycopg.OperationalError:
                    logger.warning("LLM usage settlement unavailable; reservation retained")
            return response

        for retry in range(self.retries.max_retries):
            try:
                return attempt()
            except TransientProviderError as exc:
                asked = exc.retry_after_s or 0.0
                if self.retries.stop_on_longer_wait and asked > self.retries.max_wait_s:
                    raise ProviderLimitError(
                        f"{exc}; the provider asks to wait {asked:.0f} s", asked
                    ) from exc
                wait = min(max(self.backoff_s * 2**retry, asked), self.retries.max_wait_s)
                logger.warning(
                    "llm transient error, retrying in %.1fs provider=%s model=%s error=%s",
                    wait,
                    self.provider.name,
                    model,
                    exc,
                )
                self._sleep(wait)
        return attempt()

    def _record(
        self, schema_name: str, model: str, responses: Sequence[ProviderResponse]
    ) -> LLMUsage:
        input_tokens = sum(r.input_tokens for r in responses)
        output_tokens = sum(r.output_tokens for r in responses)
        usage = LLMUsage(
            schema_name=schema_name,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=estimate_cost(self.prices, model, input_tokens, output_tokens),
            request_ids=tuple(r.request_id for r in responses if r.request_id),
            provider_calls=len(responses),
            repaired=len(responses) > 1,
        )
        self.usage_log.append(usage)
        logger.info(
            "llm call schema=%s provider=%s model=%s request_ids=%s input_tokens=%d "
            "output_tokens=%d cost_usd=%s repaired=%s",
            schema_name,
            self.provider.name,
            model,
            ",".join(usage.request_ids) or "-",
            input_tokens,
            output_tokens,
            "unknown" if usage.cost_usd is None else f"{usage.cost_usd:.6f}",
            usage.repaired,
        )
        if usage.cost_usd is None:
            logger.warning("no price for model %s in the LLM price table; cost unknown", model)
        return usage

    def _trace(
        self,
        schema_name: str,
        model: str,
        messages: Sequence[Message],
        output: str,
        usage: LLMUsage,
        started: datetime,
        error: Exception | None,
    ) -> None:
        try:
            self.tracer.record(
                TraceRecord(
                    name=schema_name,
                    model=model,
                    messages=messages,
                    output=output,
                    usage=usage,
                    started_at=started,
                    ended_at=datetime.now(UTC),
                    error=None if error is None else type(error).__name__,
                )
            )
        except Exception as exc:  # tracing must never break an LLM call
            logger.warning("llm tracing failed: %s", type(exc).__name__)


# --------------------------------------------------------------------------- factory

PROVIDERS: Mapping[str, Callable[[LLMSettings], Provider]] = {
    "groq": lambda s: GroqProvider(
        s.api_key, timeout_s=s.timeout_s, reasoning_effort=s.reasoning_effort
    ),
}


def create_llm_client(settings: LLMSettings | None = None, *, offline: bool = False) -> LLMClient:
    """Build the client for ``LLM_PROVIDER`` (default: read settings from env).

    An ``offline`` job has no learner waiting, so it sits out a per-minute rate limit. Its
    generator writes long outputs, so hidden reasoning, which shares their token limit, is
    kept low. The validator keeps its default, which is what the validator eval measured.
    """
    settings = settings or load_llm_settings()
    writer = settings.model_generator
    if offline and writer.startswith(REASONING_MODEL_PREFIX) and writer != settings.model_validator:
        effort = {writer: "low", **settings.reasoning_effort}
        settings = settings.model_copy(update={"reasoning_effort": effort})
    factory = PROVIDERS.get(settings.provider)
    if factory is None:
        supported = ", ".join(sorted(PROVIDERS))
        raise ValueError(f"unsupported LLM_PROVIDER {settings.provider!r}; supported: {supported}")
    tracer: Tracer = LangfuseTracer(settings.langfuse) if settings.langfuse else NoopTracer()
    return LLMClient(
        factory(settings),
        prices=settings.prices,
        tracer=tracer,
        retries=OFFLINE_RETRIES if offline else None,
    )


__all__ = [
    "OFFLINE_RETRIES",
    "GroqProvider",
    "LLMClient",
    "LLMOutputError",
    "LLMUsage",
    "LangfuseTracer",
    "NoopTracer",
    "Provider",
    "ProviderError",
    "ProviderLimitError",
    "ProviderResponse",
    "RetryPolicy",
    "StructuredLLM",
    "StructuredResult",
    "TransientProviderError",
    "create_llm_client",
    "estimate_cost",
]
