"""Tests for the LLM wrapper (L-50, MASTER_CONTEXT §10). No test touches the network."""

import json
import logging
from collections.abc import Callable, Sequence
from typing import Any

import httpx
import pytest
from pydantic import BaseModel, SecretStr

from listening_core.config import LLM_PRICES, LangfuseSettings, ModelPrice, load_llm_settings
from listening_core.llm.client import (
    OFFLINE_RETRIES,
    GroqProvider,
    LangfuseTracer,
    LLMClient,
    Message,
    NoopTracer,
    ProviderError,
    ProviderLimitError,
    ProviderResponse,
    RetryPolicy,
    StructuredLLM,
    TraceRecord,
    TransientProviderError,
    create_llm_client,
    estimate_cost,
)
from listening_core.llm.fake import FakeCall, FakeLLMClient, FakeLLMMissingResponseError
from listening_core.llm.structured import LLMOutputError, strip_code_fence
from listening_core.schemas.feedback import ErrorTag, Explanation

MODEL = "openai/gpt-oss-20b"
PRICES = {MODEL: ModelPrice(input_per_mtok=0.20, output_per_mtok=0.50)}
LEARNER_TEXT = "my secret learner answer: Pembertun"

VALID = json.dumps(
    {
        "why_wrong": "The surname is spelled with an o.",
        "where_in_audio": "Around 0:12, when the caller spells it.",
        "tip": "Write letters down as they are spelled.",
        "error_tag": "spelling",
    }
)
INVALID = json.dumps({"why_wrong": "missing fields", "error_tag": "careless"})


# --------------------------------------------------------------------------- helpers


class ScriptedProvider:
    """Provider that returns (or raises) scripted results in order and records calls."""

    name = "scripted"

    def __init__(self, *results: str | Exception, tokens: tuple[int, int] = (100, 20)) -> None:
        self._results = list(results)
        self._tokens = tokens
        self.calls: list[dict[str, Any]] = []

    def complete(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> ProviderResponse:
        self.calls.append(
            {
                "messages": [dict(m) for m in messages],
                "model": model,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "json_mode": json_mode,
            }
        )
        result = self._results.pop(0)
        if isinstance(result, Exception):
            raise result
        return ProviderResponse(
            text=result,
            input_tokens=self._tokens[0],
            output_tokens=self._tokens[1],
            request_id=f"req_{len(self.calls)}",
            model=model,
        )


class RecordingTracer:
    def __init__(self) -> None:
        self.records: list[TraceRecord] = []

    def record(self, trace: TraceRecord) -> None:
        self.records.append(trace)


def make_client(provider: ScriptedProvider, **kwargs: Any) -> tuple[LLMClient, list[float]]:
    sleeps: list[float] = []
    client = LLMClient(provider, prices=PRICES, sleep=sleeps.append, **kwargs)
    return client, sleeps


def explain(client: StructuredLLM) -> Explanation:
    return client.generate_structured(
        Explanation,
        "You explain IELTS listening mistakes.",
        LEARNER_TEXT,
        model=MODEL,
        temperature=0.3,
        max_tokens=500,
    )


def groq_with(handler: Callable[[httpx.Request], httpx.Response]) -> GroqProvider:
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return GroqProvider(SecretStr("gsk_test_key"), http_client=http)


def groq_ok(content: str = VALID) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-1",
            "model": MODEL,
            "choices": [{"message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": 1200, "completion_tokens": 300, "total_tokens": 1500},
            "x_groq": {"id": "req_groq_1"},
        },
    )


# --------------------------------------------------------------------------- structured output


def test_llm_client_valid_output_returns_model() -> None:
    provider = ScriptedProvider(VALID)
    client, _ = make_client(provider)

    result = explain(client)

    assert isinstance(result, Explanation)
    assert result.error_tag is ErrorTag.SPELLING
    call = provider.calls[0]
    assert call["json_mode"] is True
    assert (call["model"], call["temperature"], call["max_tokens"]) == (MODEL, 0.3, 500)
    system, user = call["messages"]
    assert system["role"] == "system" and "JSON Schema" in system["content"]
    assert '"why_wrong"' in system["content"]  # the schema itself is in the prompt
    assert user == {"role": "user", "content": LEARNER_TEXT}


def test_llm_client_invalid_then_repair_succeeds() -> None:
    provider = ScriptedProvider(INVALID, VALID)
    client, _ = make_client(provider)

    result = client.generate_structured_with_usage(
        Explanation, "sys", LEARNER_TEXT, model=MODEL, temperature=0.3, max_tokens=500
    )

    assert result.value.error_tag is ErrorTag.SPELLING
    assert result.usage.repaired is True
    assert result.usage.provider_calls == 2
    repair_messages = provider.calls[1]["messages"]
    assert [m["role"] for m in repair_messages] == ["system", "user", "assistant", "user"]
    assert repair_messages[2]["content"] == INVALID
    repair = repair_messages[3]["content"]
    assert "did not validate" in repair
    assert "where_in_audio" in repair  # missing field is named
    assert "error_tag" in repair  # bad enum value is named


def test_llm_client_invalid_json_then_repair_succeeds() -> None:
    provider = ScriptedProvider("Sure! Here is the explanation you asked for.", VALID)
    client, _ = make_client(provider)
    assert explain(client).tip.startswith("Write letters")
    assert "Invalid JSON" in provider.calls[1]["messages"][3]["content"]


def test_llm_client_invalid_twice_raises_llm_output_error() -> None:
    provider = ScriptedProvider(INVALID, INVALID)
    client, _ = make_client(provider)

    with pytest.raises(LLMOutputError, match="Explanation") as excinfo:
        explain(client)

    assert excinfo.value.raw_output == INVALID
    assert "where_in_audio" in excinfo.value.errors
    assert len(provider.calls) == 2  # exactly one repair retry
    # tokens of failed calls are still accounted for
    assert client.usage_log[-1].provider_calls == 2
    assert client.usage_log[-1].input_tokens == 200


def test_llm_client_accepts_code_fenced_json() -> None:
    client, _ = make_client(ScriptedProvider(f"```json\n{VALID}\n```"))
    assert explain(client).error_tag is ErrorTag.SPELLING


def test_strip_code_fence_leaves_plain_json_alone() -> None:
    assert strip_code_fence(f"  {VALID} ") == VALID
    assert strip_code_fence(f"```\n{VALID}\n```") == VALID


def test_llm_client_requires_model_name() -> None:
    client, _ = make_client(ScriptedProvider(VALID))
    with pytest.raises(ValueError, match="model is required"):
        client.generate_structured(
            Explanation, "sys", "user", model="", temperature=0.0, max_tokens=10
        )


# --------------------------------------------------------------------------- transient errors


def test_llm_client_transient_error_retried_once_with_backoff() -> None:
    provider = ScriptedProvider(TransientProviderError("HTTP 503"), VALID)
    client, sleeps = make_client(provider, backoff_s=1.5)

    assert explain(client).error_tag is ErrorTag.SPELLING
    assert sleeps == [1.5]
    assert len(provider.calls) == 2


def test_llm_client_transient_error_uses_retry_after_capped() -> None:
    provider = ScriptedProvider(
        TransientProviderError("HTTP 429", retry_after_s=4.0),
        VALID,
        TransientProviderError("HTTP 429", retry_after_s=3600.0),
        VALID,
    )
    client, sleeps = make_client(provider, backoff_s=1.0)
    explain(client)
    explain(client)
    assert sleeps == [4.0, 30.0]


def test_llm_client_transient_error_twice_raises() -> None:
    provider = ScriptedProvider(
        TransientProviderError("HTTP 500"), TransientProviderError("HTTP 500")
    )
    client, sleeps = make_client(provider)
    with pytest.raises(TransientProviderError):
        explain(client)
    assert len(sleeps) == 1


def test_offline_client_waits_out_rate_limits() -> None:
    busy = [TransientProviderError("HTTP 429", retry_after_s=wait) for wait in (20.0, 50.0, 0.0)]
    client, sleeps = make_client(ScriptedProvider(*busy, VALID), retries=OFFLINE_RETRIES)
    explain(client)
    assert sleeps == [20.0, 50.0, 4.0]


def test_offline_client_stops_when_the_provider_asks_for_a_long_wait() -> None:
    provider = ScriptedProvider(TransientProviderError("HTTP 429", retry_after_s=522.0), VALID)
    client, sleeps = make_client(provider, retries=OFFLINE_RETRIES)
    with pytest.raises(ProviderLimitError, match="asks to wait 522 s"):
        explain(client)
    assert sleeps == []


def test_llm_client_non_transient_error_not_retried() -> None:
    provider = ScriptedProvider(ProviderError("HTTP 400"), VALID)
    client, sleeps = make_client(provider)
    with pytest.raises(ProviderError, match="400"):
        explain(client)
    assert sleeps == []
    assert len(provider.calls) == 1


# --------------------------------------------------------------------------- accounting


def test_llm_client_accounting_tokens_and_cost() -> None:
    provider = ScriptedProvider(INVALID, VALID, tokens=(1_000, 200))
    client, _ = make_client(provider)

    usage = client.generate_structured_with_usage(
        Explanation, "sys", "user", model=MODEL, temperature=0.3, max_tokens=500
    ).usage

    assert (usage.input_tokens, usage.output_tokens) == (2_000, 400)
    # 2000 * 0.20 / 1M + 400 * 0.50 / 1M
    assert usage.cost_usd == pytest.approx(0.0006)
    assert usage.request_ids == ("req_1", "req_2")
    assert usage.schema_name == "Explanation" and usage.model == MODEL
    assert client.usage_log == [usage]
    assert client.total_cost_usd == pytest.approx(0.0006)


def test_llm_client_unknown_model_price_gives_none_cost(caplog: pytest.LogCaptureFixture) -> None:
    client, _ = make_client(ScriptedProvider(VALID))
    with caplog.at_level(logging.WARNING, logger="listening_core.llm"):
        usage = client.generate_structured_with_usage(
            Explanation, "sys", "user", model="unpriced-model", temperature=0, max_tokens=10
        ).usage
    assert usage.cost_usd is None
    assert client.total_cost_usd == 0.0
    assert "no price for model unpriced-model" in caplog.text


def test_estimate_cost_uses_price_table() -> None:
    assert estimate_cost(PRICES, MODEL, 1_000_000, 1_000_000) == pytest.approx(0.70)
    assert estimate_cost(PRICES, "other", 10, 10) is None


def test_config_price_table_has_groq_models() -> None:
    for model in ("openai/gpt-oss-20b", "openai/gpt-oss-120b"):
        assert LLM_PRICES[model].input_per_mtok > 0


# --------------------------------------------------------------------------- logging


def test_llm_client_never_logs_prompts_at_info(caplog: pytest.LogCaptureFixture) -> None:
    provider = ScriptedProvider(INVALID, VALID)
    client, _ = make_client(provider)
    with caplog.at_level(logging.DEBUG, logger="listening_core.llm"):
        explain(client)
    assert "req_1" in caplog.text  # request ids are logged
    assert LEARNER_TEXT not in caplog.text
    assert "You explain IELTS" not in caplog.text
    assert "why_wrong" not in caplog.text  # model output is not logged either


# --------------------------------------------------------------------------- Groq adapter


def test_groq_provider_sends_openai_compatible_request() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return groq_ok()

    response = groq_with(handler).complete(
        [{"role": "user", "content": "hi"}],
        model=MODEL,
        temperature=0.4,
        max_tokens=256,
        json_mode=True,
    )

    request = seen[0]
    assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer gsk_test_key"
    body = json.loads(request.content)
    assert body == {
        "model": MODEL,
        "messages": [{"role": "user", "content": "hi"}],
        "temperature": 0.4,
        "max_completion_tokens": 256,
        "response_format": {"type": "json_object"},
    }
    assert response == ProviderResponse(
        text=VALID, input_tokens=1200, output_tokens=300, request_id="req_groq_1", model=MODEL
    )


@pytest.mark.parametrize("status", [429, 500, 502, 503])
def test_groq_provider_maps_transient_status(status: int) -> None:
    provider = groq_with(lambda _: httpx.Response(status, headers={"retry-after": "2"}))
    with pytest.raises(TransientProviderError) as excinfo:
        provider.complete([], model=MODEL, temperature=0, max_tokens=1, json_mode=True)
    assert excinfo.value.retry_after_s == 2.0


def test_groq_rate_limit_error_names_the_limit_but_not_the_account() -> None:
    body = {
        "error": {"message": "Rate limit reached in organization `org_01abc` on tokens per day"}
    }
    provider = groq_with(lambda _: httpx.Response(429, json=body))
    with pytest.raises(TransientProviderError, match="tokens per day") as excinfo:
        provider.complete([], model=MODEL, temperature=0, max_tokens=1, json_mode=True)
    assert "org_01abc" not in str(excinfo.value)


def test_groq_provider_bad_request_is_not_transient() -> None:
    body = {"error": {"message": "model not found", "type": "invalid_request_error"}}
    provider = groq_with(lambda _: httpx.Response(404, json=body))
    with pytest.raises(ProviderError, match="model not found") as excinfo:
        provider.complete([], model=MODEL, temperature=0, max_tokens=1, json_mode=True)
    assert not isinstance(excinfo.value, TransientProviderError)


def test_groq_json_refusal_gets_the_repair_retry() -> None:
    refused = {"code": "json_validate_failed", "message": "bad", "failed_generation": '{"a": '}
    responses = iter([httpx.Response(400, json={"error": refused}), groq_ok()])
    client = LLMClient(groq_with(lambda _: next(responses)), prices=LLM_PRICES)
    result = client.generate_structured_with_usage(
        Explanation, "sys", "user", model=MODEL, temperature=0.3, max_tokens=500
    )
    assert result.value.error_tag is ErrorTag.SPELLING
    assert result.usage.output_tokens == 500 + 300  # the refused call counts at its upper bound


def test_groq_provider_sends_reasoning_effort_only_for_the_listed_model() -> None:
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return groq_ok()

    http = httpx.Client(transport=httpx.MockTransport(handler))
    provider = GroqProvider(SecretStr("k"), http_client=http, reasoning_effort={"writer": "low"})
    for model in ("writer", "solver"):
        provider.complete([], model=model, temperature=0, max_tokens=1, json_mode=True)
    assert [body.get("reasoning_effort") for body in bodies] == ["low", None]


def test_groq_provider_timeout_is_transient() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(TransientProviderError, match="timed out"):
        groq_with(handler).complete([], model=MODEL, temperature=0, max_tokens=1, json_mode=True)


def test_groq_provider_error_never_contains_api_key() -> None:
    provider = groq_with(lambda _: httpx.Response(401, json={"error": {"message": "bad key"}}))
    with pytest.raises(ProviderError) as excinfo:
        provider.complete([], model=MODEL, temperature=0, max_tokens=1, json_mode=True)
    assert "gsk_test_key" not in str(excinfo.value)


def test_groq_provider_requires_api_key() -> None:
    with pytest.raises(ValueError, match="LLM_API_KEY"):
        GroqProvider(SecretStr(""))


def test_llm_client_with_groq_retries_rate_limit_end_to_end() -> None:
    responses = iter([httpx.Response(429, headers={"retry-after": "1"}), groq_ok()])
    sleeps: list[float] = []
    client = LLMClient(groq_with(lambda _: next(responses)), prices=LLM_PRICES, sleep=sleeps.append)
    result = client.generate_structured_with_usage(
        Explanation, "sys", "user", model=MODEL, temperature=0.3, max_tokens=500
    )
    assert result.value.error_tag is ErrorTag.SPELLING
    assert sleeps == [1.0]
    assert result.usage.request_ids == ("req_groq_1",)
    assert result.usage.cost_usd == pytest.approx((1200 * 0.17 + 300 * 0.36) / 1_000_000)


# --------------------------------------------------------------------------- settings / factory


def test_load_llm_settings_reads_env_and_hides_key() -> None:
    settings = load_llm_settings(
        {
            "LLM_PROVIDER": "Groq",
            "LLM_API_KEY": "gsk_live_secret",
            "LLM_MODEL_GENERATOR": "openai/gpt-oss-120b",
            "LLM_MODEL_VALIDATOR": "openai/gpt-oss-20b",
            "LLM_MODEL_EXPLAINER": "openai/gpt-oss-20b",
        }
    )
    assert settings.provider == "groq"
    assert settings.model_generator == "openai/gpt-oss-120b"
    assert settings.timeout_s == 30.0
    assert settings.langfuse is None
    assert "gsk_live_secret" not in repr(settings)
    assert "gsk_live_secret" not in str(settings.model_dump())


def test_load_llm_settings_langfuse_needs_both_keys() -> None:
    assert load_llm_settings({"LANGFUSE_PUBLIC_KEY": "pk"}).langfuse is None
    langfuse = load_llm_settings(
        {"LANGFUSE_PUBLIC_KEY": "pk", "LANGFUSE_SECRET_KEY": "sk"}
    ).langfuse
    assert langfuse is not None and langfuse.host == "https://cloud.langfuse.com"


def test_create_llm_client_builds_groq_client() -> None:
    settings = load_llm_settings({"LLM_PROVIDER": "groq", "LLM_API_KEY": "gsk_x"})
    client = create_llm_client(settings)
    assert isinstance(client.provider, GroqProvider)
    assert isinstance(client.tracer, NoopTracer)


def test_create_llm_client_offline_waits_longer_and_limits_only_the_writers_reasoning() -> None:
    settings = load_llm_settings(
        {
            "LLM_PROVIDER": "groq",
            "LLM_API_KEY": "gsk_x",
            "LLM_MODEL_GENERATOR": "openai/gpt-oss-120b",
            "LLM_MODEL_VALIDATOR": "openai/gpt-oss-20b",
        }
    )
    online, offline = create_llm_client(settings), create_llm_client(settings, offline=True)
    assert isinstance(online.provider, GroqProvider) and isinstance(offline.provider, GroqProvider)
    assert online.retries == RetryPolicy() and offline.retries == OFFLINE_RETRIES
    assert online.provider._reasoning_effort == {}
    assert offline.provider._reasoning_effort == {"openai/gpt-oss-120b": "low"}


def test_create_llm_client_with_langfuse_env_uses_langfuse_tracer() -> None:
    settings = load_llm_settings(
        {
            "LLM_PROVIDER": "groq",
            "LLM_API_KEY": "gsk_x",
            "LANGFUSE_PUBLIC_KEY": "pk",
            "LANGFUSE_SECRET_KEY": "sk",
        }
    )
    assert isinstance(create_llm_client(settings).tracer, LangfuseTracer)


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"LLM_PROVIDER": "nope", "LLM_API_KEY": "gsk_x"}, "unsupported LLM_PROVIDER 'nope'"),
        ({"LLM_PROVIDER": "groq"}, "LLM_API_KEY is not set"),
    ],
)
def test_create_llm_client_rejects_bad_settings(env: dict[str, str], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        create_llm_client(load_llm_settings(env))


# --------------------------------------------------------------------------- tracing


def test_llm_client_traces_success_and_failure() -> None:
    tracer = RecordingTracer()
    client, _ = make_client(ScriptedProvider(VALID, INVALID, INVALID), tracer=tracer)
    explain(client)
    with pytest.raises(LLMOutputError):
        explain(client)
    ok, failed = tracer.records
    assert (ok.name, ok.model, ok.error) == ("Explanation", MODEL, None)
    assert ok.usage.input_tokens == 100
    assert failed.error == "LLMOutputError"
    assert len(failed.messages) == 4  # includes the repair turn


def test_llm_client_tracer_failure_does_not_break_call() -> None:
    class BrokenTracer:
        def record(self, trace: TraceRecord) -> None:
            raise RuntimeError("tracing backend down")

    client, _ = make_client(ScriptedProvider(VALID), tracer=BrokenTracer())
    assert explain(client).error_tag is ErrorTag.SPELLING


def test_langfuse_tracer_posts_generation_event() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(207, json={"successes": [], "errors": []})

    tracer = LangfuseTracer(
        LangfuseSettings(
            public_key=SecretStr("pk"), secret_key=SecretStr("sk"), host="https://lf.example/"
        ),
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    client, _ = make_client(ScriptedProvider(VALID), tracer=tracer)
    explain(client)

    request = seen[0]
    assert str(request.url) == "https://lf.example/api/public/ingestion"
    assert request.headers["authorization"].startswith("Basic ")
    event = json.loads(request.content)["batch"][0]
    assert event["type"] == "generation-create"
    assert event["body"]["model"] == MODEL
    assert event["body"]["usage"] == {"input": 100, "output": 20, "unit": "TOKENS"}


def test_langfuse_tracer_network_error_is_swallowed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    tracer = LangfuseTracer(
        LangfuseSettings(public_key=SecretStr("pk"), secret_key=SecretStr("sk")),
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    client, _ = make_client(ScriptedProvider(VALID), tracer=tracer)
    assert explain(client).error_tag is ErrorTag.SPELLING


# --------------------------------------------------------------------------- FakeLLMClient


def sample_explanation(tag: str = "spelling") -> Explanation:
    return Explanation.model_validate({**json.loads(VALID), "error_tag": tag})


def test_fake_llm_client_returns_canned_object_by_schema_name() -> None:
    fake = FakeLLMClient({"Explanation": sample_explanation()})
    result = explain(fake)
    assert result == sample_explanation()


def test_fake_llm_client_returns_fresh_copies() -> None:
    canned = sample_explanation()
    fake = FakeLLMClient({"Explanation": canned})
    first = explain(fake)
    assert first == canned and first is not canned


def test_fake_llm_client_supports_callable_dict_and_default() -> None:
    def by_prompt(call: FakeCall) -> Explanation:
        return sample_explanation("blank" if "blank" in call.user else "other")

    fake = FakeLLMClient({"Explanation": by_prompt})
    assert explain(fake).error_tag is ErrorTag.OTHER

    class Tip(BaseModel):
        text: str

    fake.add(Tip, {"text": "Listen for signposts."})
    tip = fake.generate_structured(Tip, "s", "u", model="m", temperature=0, max_tokens=1)
    assert tip.text == "Listen for signposts."

    fallback = FakeLLMClient(default=lambda call: {"text": f"default for {call.schema_name}"})
    assert fallback.generate_structured(
        Tip, "s", "u", model="m", temperature=0, max_tokens=1
    ).text == ("default for Tip")


def test_fake_llm_client_records_calls() -> None:
    fake = FakeLLMClient({"Explanation": sample_explanation()})
    explain(fake)
    call = fake.last_call
    assert call == FakeCall(
        schema_name="Explanation",
        model_cls=Explanation,
        system="You explain IELTS listening mistakes.",
        user=LEARNER_TEXT,
        model=MODEL,
        temperature=0.3,
        max_tokens=500,
    )
    assert len(fake.calls) == 1
    assert fake.usage_log[0].cost_usd == 0.0


def test_fake_llm_client_raises_without_canned_response() -> None:
    fake = FakeLLMClient({"Other": sample_explanation()})
    with pytest.raises(FakeLLMMissingResponseError, match=r"'Explanation'.*registered: Other"):
        explain(fake)
    assert len(fake.calls) == 1  # the attempt is still recorded


def test_fake_llm_client_validates_canned_data() -> None:
    fake = FakeLLMClient({"Explanation": {"why_wrong": "x"}})
    with pytest.raises(ValueError, match="where_in_audio"):
        explain(fake)


def test_fake_llm_client_last_call_without_calls_fails() -> None:
    with pytest.raises(AssertionError, match="not called"):
        _ = FakeLLMClient().last_call
