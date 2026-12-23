"""Plan a Reading passage: choose a topic and build a fact sheet."""

from __future__ import annotations

import json
import random
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from string import Template
from typing import Any, Literal, Protocol, Self, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator

from listening_core.schemas.question_bank import READING_TYPES
from listening_core.schemas.reading import ExamType

_SEED_DIR = Path(__file__).resolve().parents[2] / "seed"
_BLUEPRINT_FILE = _SEED_DIR / "reading_blueprint.yaml"
_TOPICS_FILE = _SEED_DIR / "reading_topics.yaml"
_PROMPT_FILE = Path(__file__).resolve().parents[2] / "prompts" / "reading" / "plan.v1.md"
_RANDOM = random.SystemRandom()


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


FactKind = Literal["detail", "opinion", "cause", "comparison", "definition"]


class FactClaim(_Strict):
    id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    kind: FactKind


class FactSheet(_Strict):
    claims: list[FactClaim]
    planned_absent: list[str] = Field(min_length=4, max_length=6)
    forbidden_terms: list[str] = Field(min_length=3, max_length=5)

    @model_validator(mode="after")
    def _claim_count(self) -> Self:
        if not 14 <= len(self.claims) <= 20:
            raise ValueError(
                f"FactSheet claims must contain 14-20 atomic claims; got {len(self.claims)}"
            )
        if any(not claim.text.strip() for claim in self.claims):
            raise ValueError("FactSheet claims must contain non-empty claim text")
        if any(not item.strip() for item in self.planned_absent):
            raise ValueError("planned_absent entries must be non-empty")
        if any(not item.strip() for item in self.forbidden_terms):
            raise ValueError("forbidden_terms entries must be non-empty")
        return self


class PassagePlan(_Strict):
    exam_type: ExamType
    section_no: int = Field(ge=1, le=3)
    topic: str = Field(min_length=1)
    genre: str = Field(min_length=1)
    blueprint_slice: list[dict[str, object]]
    word_target: dict[str, int]
    fact_sheet: FactSheet


class ReadingTopic(BaseModel):
    topic: str
    section: int = Field(ge=1, le=3)
    genre: str


def _read_seed(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Unable to read valid JSON-compatible YAML from {path}") from exc


def _exam_type(exam_type: str) -> ExamType:
    if exam_type == "academic":
        return "academic"
    if exam_type == "general":
        return "general"
    raise ValueError("exam_type must be 'academic' or 'general'")


def load_reading_blueprint(path: str | Path | None = None) -> dict[str, object]:
    """Load and validate the Reading blueprint for both exam types."""
    blueprint_path = Path(path) if path is not None else _BLUEPRINT_FILE
    payload = _read_seed(blueprint_path)
    if not isinstance(payload, dict):
        raise ValueError("reading_blueprint.yaml must contain an exam-type mapping")

    section_totals = {1: 13, 2: 13, 3: 14}
    validated: dict[str, object] = {}
    for exam_type in ("academic", "general"):
        exam = payload.get(exam_type)
        if not isinstance(exam, dict):
            raise ValueError(f"reading_blueprint.yaml has no {exam_type} sections")
        sections = exam.get("sections") if isinstance(exam.get("sections"), dict) else exam
        if not isinstance(sections, dict):
            raise ValueError(f"{exam_type} reading blueprint must contain sections")

        validated_sections: dict[str, object] = {}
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
                    from listening_core.schemas.question_bank import QuestionType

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
                "word_target": {"min": minimum, "max": maximum},
                "groups": groups,
            }
        validated[exam_type] = validated_sections
    return validated


def reading_section_blueprint(
    exam_type: str,
    section_no: int,
    *,
    path: str | Path | None = None,
) -> dict[str, object]:
    """Return one validated section slice from the Reading blueprint."""
    exam = _exam_type(exam_type)
    if type(section_no) is not int or section_no not in (1, 2, 3):
        raise ValueError("section_no must be between 1 and 3")
    blueprint = load_reading_blueprint(path)
    exam_sections = blueprint[exam]
    if not isinstance(exam_sections, dict):
        raise ValueError("invalid reading blueprint")
    section = exam_sections.get(str(section_no))
    if not isinstance(section, dict):
        raise ValueError(f"{exam} section {section_no} is missing")
    return section


# Short aliases make the loader convenient for nodes and tests.
load_blueprint = load_reading_blueprint
section_blueprint = reading_section_blueprint


def load_reading_topics(path: str | Path | None = None) -> dict[str, list[ReadingTopic]]:
    topics_path = Path(path) if path is not None else _TOPICS_FILE
    payload = _read_seed(topics_path)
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


def topic_library(path: str | Path | None = None) -> dict[str, list[ReadingTopic]]:
    """Alias for callers that want the complete topic catalog."""
    return load_reading_topics(path)


def topic_choices(
    exam_type: str,
    section_no: int,
    *,
    path: str | Path | None = None,
) -> list[ReadingTopic]:
    exam = _exam_type(exam_type)
    if type(section_no) is not int or section_no not in (1, 2, 3):
        raise ValueError("section_no must be between 1 and 3")
    return [topic for topic in load_reading_topics(path)[exam] if topic.section == section_no]


def _topic_key(topic: str) -> str:
    return " ".join(topic.casefold().split())


def _used_topics(state: object) -> list[str]:
    for name in ("used_topics", "batch_topics", "topics_used"):
        value = getattr(state, name, None)
        if value is None and isinstance(state, Mapping):
            value = state.get(name)
        if isinstance(value, (list, tuple, set, frozenset)):
            return [str(item) for item in value]
    return []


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
    word_target: Mapping[str, int],
) -> tuple[str, str, str]:
    """Render the plan prompt and return system, user and prompt version."""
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
            "word_target": json.dumps(dict(word_target)),
        }
    )
    return system, user, header["version"]


class PlanState(Protocol):
    exam_type: ExamType
    section_no: int

    def model_copy(
        self, *, update: Mapping[str, Any] | None = None, deep: bool = False
    ) -> Self: ...


def plan_passage[StateT: PlanState](
    state: StateT,
    *,
    llm: Any,
    model: str = "test",
    rng: random.Random | random.SystemRandom | None = None,
) -> StateT:
    """Choose an unused Reading topic, get a validated FactSheet, and attach the plan."""
    exam_type = _exam_type(str(state.exam_type))
    section_no = state.section_no
    if type(section_no) is not int or section_no not in (1, 2, 3):
        raise ValueError("section_no must be between 1 and 3")

    choices = topic_choices(exam_type, section_no)
    used = {_topic_key(topic) for topic in _used_topics(state)}
    available = [item for item in choices if _topic_key(item.topic) not in used]
    if not available:
        raise ValueError(f"No unused {exam_type} section {section_no} topic remains in the batch")

    chooser = rng or _RANDOM
    selected = chooser.choice(available)
    section = reading_section_blueprint(exam_type, section_no)
    groups = section["groups"]
    target = section["word_target"]
    if not isinstance(groups, list) or not isinstance(target, dict):
        raise ValueError("reading blueprint section is invalid")

    system, user, _prompt_version = render_plan_prompt(
        exam_type=exam_type,
        section_no=section_no,
        topic=selected.topic,
        genre=selected.genre,
        blueprint_slice=groups,
        word_target=target,
    )
    fact_sheet = llm.generate_structured(
        FactSheet,
        system,
        user,
        model=model,
        temperature=0.7,
        max_tokens=3000,
    )
    plan = PassagePlan(
        exam_type=exam_type,
        section_no=section_no,
        topic=selected.topic,
        genre=selected.genre,
        blueprint_slice=list(groups),
        word_target=dict(target),
        fact_sheet=fact_sheet,
    )

    all_used = [*_used_topics(state), selected.topic]
    unique_used = list(dict.fromkeys(all_used))
    update: dict[str, object] = {
        "topic": selected.topic,
        "blueprint_slice": list(groups),
        "plan": plan,
        "fact_sheet": fact_sheet,
    }
    state_object = cast(object, state)
    if hasattr(state, "used_topics") or isinstance(state_object, Mapping):
        update["used_topics"] = unique_used
    if isinstance(state_object, Mapping):
        copied = dict(state_object)
        copied.update(update)
        return copied  # type: ignore[return-value]
    return state.model_copy(update=update)
