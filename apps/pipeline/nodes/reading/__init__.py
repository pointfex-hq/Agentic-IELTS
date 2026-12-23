"""Register Reading nodes by their §R8 names. Nodes may request an llm keyword."""

from collections.abc import Callable

from reading_models import ReadingGenerationState

NODE_REGISTRY: dict[str, Callable[..., ReadingGenerationState]] = {}
