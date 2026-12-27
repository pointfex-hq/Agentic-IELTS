"""Register Reading nodes by their §R8 names. Nodes may request an llm keyword."""

from collections.abc import Callable

from reading_models import ReadingGenerationState

from . import check_passage, generate_questions, write_passage

NODE_REGISTRY: dict[str, Callable[..., ReadingGenerationState]] = {
    "write_passage": write_passage.write_passage,
    "check_passage": check_passage.check_passage,
    "generate_questions": generate_questions.generate_questions,
}
