"""Prompt rendering and structured script generation."""

import json
import math
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from string import Template
from typing import TYPE_CHECKING

from models import Script

from listening_core.llm.client import StructuredLLM

if TYPE_CHECKING:
    from check_script import word_range
else:
    from nodes.check_script import word_range

_PROMPT_DIR = Path(__file__).resolve().parents[1] / "prompts"
_PROMPT_FILES = {
    1: "script_section1.v2.md",
    2: "script_section2.v2.md",
    3: "script_section3.v2.md",
    4: "script_section4.v2.md",
}
_USER_PROMPT_MARKER = "<!-- user-prompt -->"
_FRONT_MATTER_PATTERN = re.compile(
    r"\A---\s*\n(?P<header>.*?)\n---\s*\n(?P<system>.*)\Z",
    re.DOTALL,
)
_VERSION_PATTERN = re.compile(r"(?m)^version:\s*(\d+)\s*$")
# About 900 spoken words, the JSON around them, and the model's reasoning.
_MAX_TOKENS = 6000
QuestionPlan = Sequence[Mapping[str, object]]


def _format_question_plan(question_plan: QuestionPlan) -> str:
    try:
        return json.dumps(
            question_plan,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("question_plan must contain JSON-serializable values") from exc


def _strip_front_matter(content: str, prompt_file: str) -> tuple[str, int]:
    match = _FRONT_MATTER_PATTERN.match(content)
    if match is None:
        raise ValueError(f"{prompt_file} must have valid YAML front matter")
    version_match = _VERSION_PATTERN.search(match.group("header"))
    if version_match is None:
        raise ValueError(f"{prompt_file} front matter must contain a version")
    return match.group("system"), int(version_match.group(1))


def render_script_prompt(
    *,
    section_no: int,
    topic: str,
    accent_profile: str,
    target_duration_s: float,
    question_plan: QuestionPlan,
    retry_feedback: str = "",
) -> tuple[str, str, int]:
    """Load the selected section prompt and render messages with its version."""
    try:
        prompt_file = _PROMPT_FILES[section_no]
    except KeyError as exc:
        raise ValueError("section_no must be between 1 and 4") from exc
    if not math.isfinite(target_duration_s) or target_duration_s <= 0:
        raise ValueError("target_duration_s must be a finite positive number")

    min_words, target_words, max_words = word_range(target_duration_s)
    content = (_PROMPT_DIR / prompt_file).read_text(encoding="utf-8")
    content, prompt_version = _strip_front_matter(content, prompt_file)
    if content.count(_USER_PROMPT_MARKER) != 1:
        raise ValueError(f"{prompt_file} must contain exactly one user-prompt marker")
    system, user_template = content.split(_USER_PROMPT_MARKER, maxsplit=1)
    user = Template(user_template).substitute(
        section_no=section_no,
        topic=topic,
        accent_profile=accent_profile,
        target_duration_s=target_duration_s,
        min_words=min_words,
        target_words=target_words,
        max_words=max_words,
        question_plan=_format_question_plan(question_plan),
        retry_feedback=retry_feedback or "None.",
    )
    return system.strip(), user.strip(), prompt_version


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
) -> tuple[Script, int]:
    """Generate a validated script and return the prompt version used."""
    system, user, prompt_version = render_script_prompt(
        section_no=section_no,
        topic=topic,
        accent_profile=accent_profile,
        target_duration_s=target_duration_s,
        question_plan=question_plan,
        retry_feedback=retry_feedback,
    )
    script = llm.generate_structured(
        Script, system, user, model=model, temperature=0.8, max_tokens=_MAX_TOKENS
    )
    return script, prompt_version
