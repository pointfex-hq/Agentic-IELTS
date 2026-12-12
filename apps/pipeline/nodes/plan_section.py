"""Choose a section topic, accent profile and question blueprint."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol, Self

from listening_core.schemas.question_bank import QuestionType

_SEED_DIR = Path(__file__).resolve().parents[1] / "seed"
_TOPICS_FILE = _SEED_DIR / "topics.yaml"
_BLUEPRINT_FILE = _SEED_DIR / "blueprint.yaml"


class PlanState(Protocol):
    section_no: int
    topic: str

    def model_copy(
        self, *, update: Mapping[str, Any] | None = None, deep: bool = False
    ) -> Self: ...


def _read_seed(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Unable to read valid JSON-compatible YAML from {path}") from exc


def _section_no(value: int) -> None:
    if value not in range(1, 5):
        raise ValueError("section_no must be between 1 and 4")


def section_blueprint(section_no: int) -> dict[str, object]:
    """Return one validated section entry from the seed blueprint."""
    _section_no(section_no)
    payload = _read_seed(_BLUEPRINT_FILE)
    if not isinstance(payload, dict) or not isinstance(payload.get("sections"), dict):
        raise ValueError("blueprint.yaml must contain a sections mapping")
    raw = payload["sections"].get(str(section_no))
    if not isinstance(raw, dict):
        raise ValueError(f"blueprint.yaml has no section {section_no}")

    duration = raw.get("target_duration_s")
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or duration <= 0:
        raise ValueError(f"section {section_no} must have a positive target_duration_s")

    raw_groups = raw.get("groups")
    if not isinstance(raw_groups, list) or not raw_groups:
        raise ValueError(f"section {section_no} must have at least one group")
    groups: list[dict[str, object]] = []
    total = 0
    for raw_group in raw_groups:
        if not isinstance(raw_group, dict):
            raise ValueError(f"section {section_no} has an invalid group")
        raw_type = raw_group.get("type")
        if not isinstance(raw_type, str):
            raise ValueError(f"section {section_no} has an unsupported question type")
        try:
            question_type = QuestionType(raw_type)
        except ValueError as exc:
            raise ValueError(f"section {section_no} has an unsupported question type") from exc
        count = raw_group.get("count")
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise ValueError(f"section {section_no} has an invalid group count")
        total += count
        groups.append({"type": question_type.value, "count": count})
    if total != 10:
        raise ValueError(f"section {section_no} blueprint must contain exactly 10 questions")
    return {"target_duration_s": float(duration), "groups": groups}


def target_duration_s(section_no: int) -> float:
    duration = section_blueprint(section_no)["target_duration_s"]
    if isinstance(duration, bool) or not isinstance(duration, (int, float)):
        raise TypeError(f"section {section_no} target_duration_s must be numeric")
    return float(duration)


def _topic_entry(section_no: int) -> tuple[str, str]:
    payload = _read_seed(_TOPICS_FILE)
    if not isinstance(payload, dict) or not isinstance(payload.get("topics"), list):
        raise ValueError("topics.yaml must contain a topics list")
    topics = payload["topics"]
    if not topics:
        raise ValueError("topics.yaml must contain at least one topic")
    item = topics[(section_no - 1) % len(topics)]
    if not isinstance(item, dict):
        raise ValueError("topics.yaml contains an invalid topic")
    topic = item.get("topic")
    accent = item.get("accent_profile")
    if not isinstance(topic, str) or not topic.strip():
        raise ValueError("topics.yaml topics need a non-empty topic")
    if not isinstance(accent, str) or not accent.strip():
        raise ValueError("topics.yaml topics need a non-empty accent_profile")
    return topic.strip(), accent.strip()


def plan_section[StateT: PlanState](state: StateT) -> StateT:
    """Fill topic, accent and the question plan using the repository seed defaults."""
    _section_no(state.section_no)
    default_topic, accent_profile = _topic_entry(state.section_no)
    topic = state.topic.strip() or default_topic
    blueprint = section_blueprint(state.section_no)
    groups = blueprint["groups"]
    if not isinstance(groups, list):
        raise ValueError("blueprint groups must be a list")
    return state.model_copy(
        update={
            "topic": topic,
            "accent_profile": accent_profile,
            "blueprint_slice": groups,
        }
    )
