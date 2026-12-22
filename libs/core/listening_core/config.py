"""Settings from environment variables (MASTER_CONTEXT §13).

Only LLM settings live here for now (L-50). Other modules add their own settings later.
Secrets are read from env only and are stored as ``SecretStr`` so they never appear in
logs, ``repr()`` or error messages.
"""

import os
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class ModelPrice(BaseModel):
    """Price of one model in USD per 1 million tokens."""

    model_config = ConfigDict(frozen=True)

    input_per_mtok: float = Field(ge=0)
    output_per_mtok: float = Field(ge=0)


# Price table used for cost estimates (USD per 1M tokens). Source: Groq model list
# (console.groq.com/docs/models), checked 2026-12-10. Update here when prices change;
# code never hard-codes prices. Models without a listed price get cost_usd=None.
LLM_PRICES: Mapping[str, ModelPrice] = {
    "openai/gpt-oss-120b": ModelPrice(input_per_mtok=0.33, output_per_mtok=0.71),
    "openai/gpt-oss-20b": ModelPrice(input_per_mtok=0.17, output_per_mtok=0.36),
}


class LangfuseSettings(BaseModel):
    model_config = ConfigDict(frozen=True)

    public_key: SecretStr
    secret_key: SecretStr
    host: str = "https://cloud.langfuse.com"


class LLMSettings(BaseModel):
    """LLM provider settings. Build with :func:`load_llm_settings`."""

    # model_* field names mirror the LLM_MODEL_* env vars, so allow the "model_" prefix.
    model_config = ConfigDict(frozen=True, protected_namespaces=())

    provider: str = ""
    api_key: SecretStr = SecretStr("")
    model_generator: str = ""
    model_validator: str = ""
    model_validator_alt: str = ""
    model_explainer: str = ""
    timeout_s: float = Field(default=30.0, gt=0)
    # Model -> effort for models that reason before they answer; others use their default.
    reasoning_effort: Mapping[str, str] = Field(default_factory=dict)
    prices: Mapping[str, ModelPrice] = Field(default_factory=lambda: dict(LLM_PRICES))
    langfuse: LangfuseSettings | None = None


def load_llm_settings(env: Mapping[str, str] | None = None) -> LLMSettings:
    """Read LLM settings from ``env`` (defaults to ``os.environ``).

    Langfuse tracing is enabled only when both LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY
    are set; LANGFUSE_HOST is optional.
    """
    env = os.environ if env is None else env

    def get(name: str) -> str:
        return env.get(name, "").strip()

    langfuse = None
    if get("LANGFUSE_PUBLIC_KEY") and get("LANGFUSE_SECRET_KEY"):
        langfuse = LangfuseSettings(
            public_key=SecretStr(get("LANGFUSE_PUBLIC_KEY")),
            secret_key=SecretStr(get("LANGFUSE_SECRET_KEY")),
            host=get("LANGFUSE_HOST") or LangfuseSettings.model_fields["host"].default,
        )
    return LLMSettings(
        provider=get("LLM_PROVIDER").lower(),
        api_key=SecretStr(get("LLM_API_KEY")),
        model_generator=get("LLM_MODEL_GENERATOR"),
        model_validator=get("LLM_MODEL_VALIDATOR"),
        model_validator_alt=get("LLM_MODEL_VALIDATOR_ALT"),
        model_explainer=get("LLM_MODEL_EXPLAINER"),
        langfuse=langfuse,
    )


DEFAULT_READING_EXAM_SECONDS = 3600
DEFAULT_READING_GRACE_SECONDS = 10


class ReadingSettings(BaseModel):
    """Reading module timing settings (§R2, §R12). Build with :func:`load_reading_settings`."""

    model_config = ConfigDict(frozen=True)

    exam_seconds: int = Field(default=DEFAULT_READING_EXAM_SECONDS, gt=0)
    grace_seconds: int = Field(default=DEFAULT_READING_GRACE_SECONDS, ge=0)


def _int_env(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc


def load_reading_settings(env: Mapping[str, str] | None = None) -> ReadingSettings:
    """Read Reading timing settings from ``env`` (defaults to ``os.environ``)."""
    source = os.environ if env is None else env
    return ReadingSettings(
        exam_seconds=_int_env(source, "READING_EXAM_SECONDS", DEFAULT_READING_EXAM_SECONDS),
        grace_seconds=_int_env(source, "READING_GRACE_SECONDS", DEFAULT_READING_GRACE_SECONDS),
    )


def daily_budget_usd() -> Decimal | None:
    raw = os.getenv("LLM_DAILY_BUDGET_USD", "").strip()
    if not raw:
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError("LLM_DAILY_BUDGET_USD must be a finite nonnegative amount") from exc
    if not value.is_finite() or value < 0:
        raise ValueError("LLM_DAILY_BUDGET_USD must be a finite nonnegative amount")
    return value
