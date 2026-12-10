"""Prompt rendering and structured script generation."""

import json
import math
from collections.abc import Mapping
from pathlib import Path
from string import Template

from models import Script

from listening_core.llm.client import StructuredLLM

_PROMPT_DIR = Path(__file__).resolve().parents[1] / "prompts"
_PROMPT_FILES = {
    1: "script_section1.v1.md",
    2: "script_section2.v1.md",
    3: "script_section3.v1.md",
    4: "script_section4.v1.md",
}
_USER_PROMPT_MARKER = "<!-- user-prompt -->"
_MAX_TOKENS = 4000
QuestionPlan = str | Mapping[str, object]


def _format_question_plan(question_plan: QuestionPlan) -> str:
    if isinstance(question_plan, str):
        return question_plan
    try:
        return json.dumps(
            dict(question_plan),
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("question_plan must contain JSON-serializable values") from exc


def render_script_prompt(
    *,
    section_no: int,
    topic: str,
    accent_profile: str,
    target_duration_s: float,
    question_plan: QuestionPlan,
    retry_feedback: str = "",
) -> tuple[str, str]:
    """Load the selected section prompt and render its system and user messages."""
    try:
        prompt_file = _PROMPT_FILES[section_no]
    except KeyError as exc:
        raise ValueError("section_no must be between 1 and 4") from exc
    if not math.isfinite(target_duration_s) or target_duration_s <= 0:
        raise ValueError("target_duration_s must be a finite positive number")

    content = (_PROMPT_DIR / prompt_file).read_text(encoding="utf-8")
    if content.count(_USER_PROMPT_MARKER) != 1:
        raise ValueError(f"{prompt_file} must contain exactly one user-prompt marker")
    system, user_template = content.split(_USER_PROMPT_MARKER, maxsplit=1)
    user = Template(user_template).substitute(
        section_no=section_no,
        topic=topic,
        accent_profile=accent_profile,
        target_duration_s=target_duration_s,
        question_plan=_format_question_plan(question_plan),
        retry_feedback=retry_feedback or "None.",
    )
    return system.strip(), user.strip()


def write_script(
    llm: StructuredLLM,
    *,
    section_no: int,
    topic: str,
    accent_profile: str,
    target_duration_s: float,
    question_plan: QuestionPlan,
    model: str,
    retry_feedback: str = "",
) -> Script:
    """Generate a Pydantic-validated script through the shared structured LLM client."""
    system, user = render_script_prompt(
        section_no=section_no,
        topic=topic,
        accent_profile=accent_profile,
        target_duration_s=target_duration_s,
        question_plan=question_plan,
        retry_feedback=retry_feedback,
    )
    return llm.generate_structured(
        Script,
        system,
        user,
        model=model,
        temperature=0.8,
        max_tokens=_MAX_TOKENS,
    )
