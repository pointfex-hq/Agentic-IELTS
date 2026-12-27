"""Plan a Reading passage: choose a topic and build a fact sheet (§R8 step 1, R-15)."""

import json
import random
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from string import Template
from typing import Any

from pydantic import BaseModel, Field
from reading_models import FactSheet, PassagePlan, ReadingGenerationState

from listening_core.config import load_llm_settings
from listening_core.llm.client import StructuredLLM
from listening_core.llm.fake import FakeLLMMissingResponseError
from listening_core.schemas.question_bank import READING_TYPES, QuestionType

_SEED_DIR = Path(__file__).resolve().parents[2] / "seed"
_BLUEPRINT_FILE = _SEED_DIR / "reading_blueprint.yaml"
_TOPICS_FILE = _SEED_DIR / "reading_topics.yaml"
_PROMPT_FILE = Path(__file__).resolve().parents[2] / "prompts" / "reading" / "plan.v1.md"
_RANDOM = random.SystemRandom()


class ReadingTopic(BaseModel):
    topic: str
    section: int = Field(ge=1, le=3)
    genre: str


def _read_seed(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Unable to read valid JSON-compatible YAML from {path}") from exc


def load_reading_blueprint(path: Path | None = None) -> dict[str, dict[str, dict[str, Any]]]:
    """Load and validate the Reading blueprint for both exam types."""
    payload = _read_seed(path or _BLUEPRINT_FILE)
    if not isinstance(payload, dict):
        raise ValueError("reading_blueprint.yaml must contain an exam-type mapping")

    section_totals = {1: 13, 2: 13, 3: 14}
    validated: dict[str, dict[str, dict[str, Any]]] = {}
    for exam_type in ("academic", "general"):
        exam = payload.get(exam_type)
        if not isinstance(exam, dict):
            raise ValueError(f"reading_blueprint.yaml has no {exam_type} sections")
        sections = exam.get("sections") if isinstance(exam.get("sections"), dict) else exam
        if not isinstance(sections, dict):
            raise ValueError(f"{exam_type} reading blueprint must contain sections")

        validated_sections: dict[str, dict[str, Any]] = {}
        for section_no in (1, 2, 3):
            key = str(section_no)
            section = sections.get(key)
            if not isinstance(section, dict):
                raise ValueError(f"{exam_type} reading blueprint has no section {section_no}")

            texts = section.get("texts")
            if isinstance(texts, bool) or not (
                isinstance(texts, int)
                or (
                    isinstance(texts, list)
                    and texts
                    and all(
                        isinstance(value, int) and not isinstance(value, bool) for value in texts
                    )
                )
            ):
                raise ValueError(f"{exam_type} section {section_no} has an invalid texts value")

            target = section.get("word_target")
            if isinstance(target, dict):
                minimum = target.get("min")
                maximum = target.get("max")
            elif isinstance(target, list) and len(target) == 2:
                minimum, maximum = target
            else:
                minimum = maximum = None
            if (
                isinstance(minimum, bool)
                or isinstance(maximum, bool)
                or not isinstance(minimum, int)
                or not isinstance(maximum, int)
                or minimum <= 0
                or maximum < minimum
            ):
                raise ValueError(
                    f"{exam_type} section {section_no} has an invalid word_target range"
                )

            raw_groups = section.get("groups")
            if not isinstance(raw_groups, list) or not raw_groups:
                raise ValueError(f"{exam_type} section {section_no} has no groups")
            groups: list[dict[str, object]] = []
            total = 0
            for raw_group in raw_groups:
                if not isinstance(raw_group, dict):
                    raise ValueError(f"{exam_type} section {section_no} has an invalid group")
                raw_type = raw_group.get("type")
                if not isinstance(raw_type, str):
                    raise ValueError(
                        f"{exam_type} section {section_no} has an invalid question type"
                    )
                try:
                    question_type = QuestionType(raw_type)
                except ValueError as exc:
                    raise ValueError(
                        f"{exam_type} section {section_no} has an unsupported question type "
                        f"{raw_type!r}"
                    ) from exc
                if question_type not in READING_TYPES:
                    raise ValueError(
                        f"{exam_type} section {section_no} contains Listening-only or invalid "
                        f"type {raw_type!r}"
                    )
                count = raw_group.get("count")
                if isinstance(count, bool) or not isinstance(count, int) or count < 1:
                    raise ValueError(f"{exam_type} section {section_no} has an invalid group count")
                total += count
                groups.append({"type": question_type.value, "count": count})
            if total != section_totals[section_no]:
                raise ValueError(
                    f"{exam_type} section {section_no} blueprint must sum to "
                    f"{section_totals[section_no]} questions; got {total}"
                )
            validated_sections[key] = {
                "texts": texts,
                "word_target": (minimum, maximum),
                "groups": groups,
            }
        validated[exam_type] = validated_sections
    return validated


def load_reading_topics(path: Path | None = None) -> dict[str, list[ReadingTopic]]:
    payload = _read_seed(path or _TOPICS_FILE)
    if not isinstance(payload, dict):
        raise ValueError("reading_topics.yaml must contain an exam-type mapping")
    result: dict[str, list[ReadingTopic]] = {}
    for exam_type in ("academic", "general"):
        raw_topics = payload.get(exam_type)
        if not isinstance(raw_topics, list) or not raw_topics:
            raise ValueError(f"reading_topics.yaml has no {exam_type} topics")
        result[exam_type] = [ReadingTopic.model_validate(item) for item in raw_topics]
    if len(result["academic"]) < 30:
        raise ValueError(
            f"reading_topics.yaml needs at least 30 Academic topics; got {len(result['academic'])}"
        )
    if len(result["general"]) < 20:
        raise ValueError(
            f"reading_topics.yaml needs at least 20 General Training topics; "
            f"got {len(result['general'])}"
        )
    return result


def _topic_key(topic: str) -> str:
    return " ".join(topic.casefold().split())


def choose_topic(state: ReadingGenerationState, rng: random.Random) -> ReadingTopic:
    """Choose a topic from what the state already holds, so a batch does not repeat one.

    - ``state.topic`` set by the caller: that seed topic. A batch that plans its topics first
      passes them this way, as the Listening batch does.
    - ``state.plan`` left by an earlier run: the next seed topic of this section. Row k is the
      k-th topic of each section: a later section keeps the row, any other step moves to the
      next one. After the last topic of a section the list starts again.
    - otherwise: a random topic of the section.
    """
    topics = load_reading_topics()
    choices = [entry for entry in topics[state.exam_type] if entry.section == state.section_no]
    if not choices:
        raise ValueError(
            f"reading_topics.yaml has no {state.exam_type} topic for section {state.section_no}"
        )
    given, plan = _topic_key(state.topic), state.plan
    if given and (plan is None or given != _topic_key(plan.topic)):
        for entry in choices:
            if _topic_key(entry.topic) == given:
                return entry
        raise ValueError(
            f"reading_topics.yaml has no topic {state.topic!r} for {state.exam_type} "
            f"section {state.section_no}"
        )
    if plan is not None:
        earlier = topics[plan.exam_type]
        for previous in earlier:
            if _topic_key(previous.topic) == _topic_key(plan.topic):
                row = [e for e in earlier if e.section == previous.section].index(previous)
                if state.section_no <= previous.section:
                    row += 1
                return choices[row % len(choices)]
    return rng.choice(choices)


def _prompt() -> tuple[dict[str, str], str, str]:
    text = _PROMPT_FILE.read_text(encoding="utf-8")
    match = re.match(r"\A---\s*\n(?P<header>.*?)\n---\s*\n(?P<body>.*)\Z", text, re.DOTALL)
    if match is None:
        raise ValueError("plan.v1.md needs front matter")
    header = dict(re.findall(r"(?m)^(\w+):\s*(.+?)\s*$", match.group("header")))
    body = match.group("body")
    if body.count("<!-- user-prompt -->") != 1:
        raise ValueError("plan.v1.md needs exactly one user-prompt marker")
    system, user = body.split("<!-- user-prompt -->")
    return header, system.strip(), user.strip()


def render_plan_prompt(
    *,
    exam_type: str,
    section_no: int,
    topic: str,
    genre: str,
    blueprint_slice: Sequence[Mapping[str, object]],
    word_target: tuple[int, int],
) -> tuple[str, str]:
    """Render the plan prompt and return the system and user messages."""
    header, system, user_template = _prompt()
    if header.get("name") != "plan" or header.get("version") != "1":
        raise ValueError("plan.v1.md has an invalid name or version")
    identifiers = set(header["inputs"].replace(" ", "").split(","))
    expected = {
        "exam_type",
        "section_no",
        "topic",
        "genre",
        "blueprint_slice",
        "word_target",
    }
    if identifiers != expected:
        raise ValueError("plan.v1.md declares unexpected inputs")
    user = Template(user_template).substitute(
        {
            "exam_type": exam_type,
            "section_no": section_no,
            "topic": topic,
            "genre": genre,
            "blueprint_slice": json.dumps(list(blueprint_slice)),
            "word_target": json.dumps({"min": word_target[0], "max": word_target[1]}),
        }
    )
    return system, user


def plan_passage(
    state: ReadingGenerationState, *, llm: StructuredLLM, rng: random.Random | None = None
) -> ReadingGenerationState:
    """Choose a topic, get its fact sheet from the LLM and attach the plan."""
    selected = choose_topic(state, rng or _RANDOM)
    section = load_reading_blueprint()[state.exam_type][str(state.section_no)]
    system, user = render_plan_prompt(
        exam_type=state.exam_type,
        section_no=state.section_no,
        topic=selected.topic,
        genre=selected.genre,
        blueprint_slice=section["groups"],
        word_target=section["word_target"],
    )
    try:
        fact_sheet = llm.generate_structured(
            FactSheet,
            system,
            user,
            model=load_llm_settings().model_generator,
            temperature=0.7,
            max_tokens=3000,
        )
    except FakeLLMMissingResponseError:
        if state.plan is None:
            return state  # `reading section --fake` (R-14) has no canned answers
        raise
    texts = [*(c.text for c in fact_sheet.claims), *fact_sheet.planned_absent]
    if not all(text.strip() for text in [*texts, *fact_sheet.forbidden_terms]):
        raise ValueError(
            "the fact sheet has a blank claim, planned_absent or forbidden_terms entry"
        )
    plan = PassagePlan(
        exam_type=state.exam_type,
        topic=selected.topic,
        genre=selected.genre,
        blueprint_slice=section["groups"],
        word_target=section["word_target"],
    )
    return state.model_copy(
        update={
            "topic": plan.topic,
            "blueprint_slice": plan.blueprint_slice,
            "plan": plan,
            "fact_sheet": fact_sheet,
            # A new plan starts a new section: drop what an earlier run left in the state.
            "passage": None,
            "groups": [],
            "validation": None,
            "retry_count": 0,
            "status": "running",
        }
    )
