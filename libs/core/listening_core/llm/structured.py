"""Structured output helpers: ask for JSON matching a Pydantic schema and validate it (§10)."""

import json
import re

from pydantic import BaseModel, ValidationError

# Some models wrap JSON in a Markdown code fence even in JSON mode.
_CODE_FENCE = re.compile(r"^\s*```(?:json)?\s*\n(?P<body>.*?)\n?\s*```\s*$", re.DOTALL)
# Cap on how much invalid output and error text is echoed back in a repair prompt.
_MAX_ECHO_CHARS = 4000


class LLMOutputError(Exception):
    """The model's output did not match the schema, even after one repair retry."""

    def __init__(self, schema_name: str, errors: str, raw_output: str) -> None:
        super().__init__(
            f"LLM output does not match schema {schema_name} after repair retry: {errors}"
        )
        self.schema_name = schema_name
        self.errors = errors
        self.raw_output = raw_output


def schema_instructions(model_cls: type[BaseModel]) -> str:
    """Instructions appended to the system prompt so the model returns matching JSON."""
    schema = json.dumps(model_cls.model_json_schema(), sort_keys=True, ensure_ascii=False)
    return (
        "Respond with a single JSON object and nothing else: no prose, no Markdown. "
        f"The JSON object must validate against this JSON Schema:\n{schema}"
    )


def strip_code_fence(text: str) -> str:
    match = _CODE_FENCE.match(text)
    return match.group("body") if match else text.strip()


def parse_structured[T: BaseModel](model_cls: type[T], text: str) -> T:
    """Validate raw model output against ``model_cls``. Raises ``ValidationError``."""
    return model_cls.model_validate_json(strip_code_fence(text))


def describe_validation_error(error: ValidationError) -> str:
    """Short, prompt-safe description of what was wrong (no input values echoed)."""
    lines = []
    for item in error.errors(include_url=False, include_input=False):
        location = ".".join(str(part) for part in item["loc"]) or "<root>"
        lines.append(f"- {location}: {item['msg']}")
    return "\n".join(lines)[:_MAX_ECHO_CHARS]


def repair_prompt(errors: str) -> str:
    """User message for the single repair retry."""
    return (
        "Your previous reply did not validate against the JSON Schema. Errors:\n"
        f"{errors}\n"
        "Reply again with only the corrected JSON object."
    )


def truncate_for_echo(text: str) -> str:
    return text[:_MAX_ECHO_CHARS]
