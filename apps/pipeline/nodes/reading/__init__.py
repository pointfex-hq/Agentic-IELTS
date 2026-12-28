"""Register Reading nodes by their §R8 names. Nodes may request an llm keyword."""

from collections.abc import Callable

from reading_models import ReadingGenerationState

from . import (
    check_passage,
    extract_keys_evidence,
    generate_questions,
    plan_passage,
    save_to_bank,
    validate_solver,
    verify_evidence,
    write_passage,
)

NODE_REGISTRY: dict[str, Callable[..., ReadingGenerationState]] = {
    "plan_passage": plan_passage.plan_passage,
    "write_passage": write_passage.write_passage,
    "check_passage": check_passage.check_passage,
    "generate_questions": generate_questions.generate_questions,
    "extract_keys_evidence": extract_keys_evidence.extract_keys_evidence,
    "verify_evidence": verify_evidence.verify_evidence,
    "validate_solver": validate_solver.validate_solver,
    "save_to_bank": save_to_bank.save_to_bank,
}
