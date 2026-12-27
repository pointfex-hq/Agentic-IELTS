"""Reading content-pipeline nodes."""

from collections.abc import Callable
from typing import TYPE_CHECKING

from reading_models import ReadingGenerationState

from . import check_passage, generate_questions, write_passage

NODE_REGISTRY: dict[str, Callable[..., ReadingGenerationState]] = {
    "write_passage": write_passage.write_passage,
    "check_passage": check_passage.check_passage,
    "generate_questions": generate_questions.generate_questions,
}

if TYPE_CHECKING:
    from reading.plan_passage import (
        FactClaim,
        FactSheet,
        PassagePlan,
        ReadingTopic,
        load_reading_blueprint,
        load_reading_topics,
        plan_passage,
        reading_section_blueprint,
        render_plan_prompt,
        topic_choices,
        topic_library,
    )
else:
    from nodes.reading.plan_passage import (
        FactClaim,
        FactSheet,
        PassagePlan,
        ReadingTopic,
        load_reading_blueprint,
        load_reading_topics,
        plan_passage,
        reading_section_blueprint,
        render_plan_prompt,
        topic_choices,
        topic_library,
    )

__all__ = [
    "NODE_REGISTRY",
    "FactClaim",
    "FactSheet",
    "PassagePlan",
    "ReadingTopic",
    "load_reading_blueprint",
    "load_reading_topics",
    "plan_passage",
    "reading_section_blueprint",
    "render_plan_prompt",
    "topic_choices",
    "topic_library",
]
