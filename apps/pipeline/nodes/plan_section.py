"""Choose a section topic, accent profile and question blueprint."""

import json
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, Self

from listening_core.schemas.question_bank import QuestionType

if TYPE_CHECKING:
    from generate_questions import GroupRequest, group_sizes
else:
    from nodes.generate_questions import GroupRequest, group_sizes

_SEED_DIR = Path(__file__).resolve().parents[1] / "seed"
_TOPICS_FILE = _SEED_DIR / "topics.yaml"
_BLUEPRINT_FILE = _SEED_DIR / "blueprint.yaml"

MAX_GROUPS_PER_SECTION = 4  # R-STR-04
_RANDOM = random.SystemRandom()


class PlanState(Protocol):
    section_no: int
    topic: str
    accent_profile: str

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


def planned_group_count(blueprint_slice: Sequence[Mapping[str, object]]) -> int:
    """How many question groups generate_questions will write for this slice."""
    return sum(len(group_sizes(GroupRequest.model_validate(item))) for item in blueprint_slice)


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
    written = planned_group_count(groups)
    if written > MAX_GROUPS_PER_SECTION:
        raise ValueError(
            f"section {section_no} blueprint makes {written} question groups; a section may "
            f"have at most {MAX_GROUPS_PER_SECTION} (R-STR-04, mcq_single is one per group)"
        )
    return {"target_duration_s": float(duration), "groups": groups}


def target_duration_s(section_no: int) -> float:
    duration = section_blueprint(section_no)["target_duration_s"]
    if isinstance(duration, bool) or not isinstance(duration, (int, float)):
        raise TypeError(f"section {section_no} target_duration_s must be numeric")
    return float(duration)


def _non_empty_strings(value: object, what: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"topics.yaml needs a non-empty list of {what}")
    if not all(isinstance(item, str) and item.strip() for item in value):
        raise ValueError(f"topics.yaml {what} must be non-empty strings")
    return [item.strip() for item in value]


@dataclass(frozen=True)
class SeedTopic:
    """One topics.yaml entry, tagged with its section type (1-4) and accent profile."""

    topic: str
    section_no: int
    accent_profile: str


def topic_key(topic: str) -> str:
    """Compare topics ignoring case and spacing, so near-identical entries count as duplicates."""
    return " ".join(topic.casefold().split())


def topic_library() -> tuple[list[SeedTopic], list[str]]:
    """All seed topics, in file order, and the accent profiles they may use.

    Every topic needs a section (1-4) and one of the listed accent profiles; a topic may
    appear only once in the whole file.
    """
    payload = _read_seed(_TOPICS_FILE)
    if not isinstance(payload, dict) or not isinstance(payload.get("topics"), list):
        raise ValueError("topics.yaml must contain a topics list")
    accents = _non_empty_strings(payload.get("accent_profiles"), "accent_profiles")
    entries: list[SeedTopic] = []
    seen: set[str] = set()
    for item in payload["topics"]:
        if not isinstance(item, dict):
            raise ValueError("topics.yaml contains an invalid topic")
        topic, section_no, accent = (
            item.get("topic"),
            item.get("section"),
            item.get("accent_profile"),
        )
        if not isinstance(topic, str) or not topic.strip():
            raise ValueError("topics.yaml topics need a non-empty topic")
        if type(section_no) is not int or section_no not in range(1, 5):
            raise ValueError(f"topics.yaml topic {topic!r} needs a section from 1 to 4")
        if accent not in accents:
            raise ValueError(f"topics.yaml topic {topic!r} needs an accent_profile from {accents}")
        if topic_key(topic) in seen:
            raise ValueError(f"topics.yaml lists the topic {topic.strip()!r} more than once")
        seen.add(topic_key(topic))
        entries.append(SeedTopic(topic.strip(), section_no, accent))
    if not entries:
        raise ValueError("topics.yaml must contain at least one topic")
    return entries, accents


def topic_choices(section_no: int) -> tuple[list[str], list[str]]:
    """Return the seed topics for one section and the accent profiles to pick from."""
    _section_no(section_no)
    entries, accents = topic_library()
    topics = [entry.topic for entry in entries if entry.section_no == section_no]
    if not topics:
        raise ValueError(f"topics.yaml has no topic for section {section_no}")
    return topics, accents


def plan_section[StateT: PlanState](state: StateT, *, rng: random.Random | None = None) -> StateT:
    """Fill topic, accent and the question plan from the repository seed files.

    A random seed topic brings its tagged accent. A topic or accent already in the state is
    kept, so planning again (the graph's first node after ``run_generation`` planned the run)
    does not change them.
    """
    _section_no(state.section_no)
    chooser = rng or _RANDOM
    entries, accents = topic_library()
    choices = [entry for entry in entries if entry.section_no == state.section_no]
    if not choices:
        raise ValueError(f"topics.yaml has no topic for section {state.section_no}")
    given = state.topic.strip()
    if given:
        # A seed topic keeps its tagged accent; any other topic gets a random accent.
        tagged = [entry for entry in choices if topic_key(entry.topic) == topic_key(given)]
        topic, accent = given, tagged[0].accent_profile if tagged else chooser.choice(accents)
    else:
        entry = chooser.choice(choices)
        topic, accent = entry.topic, entry.accent_profile
    accent_profile = state.accent_profile.strip() or accent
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
