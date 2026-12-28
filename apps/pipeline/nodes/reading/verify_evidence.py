"""Verify a Reading section after R-20 has supplied keys and quotes (§R8 step 6)."""

from reading_models import ReadingGenerationState, SolverValidation
from validation.reading_rules import Section, describe_items, validate_section

from listening_core.schemas.question_bank import QuestionGroup, TextEvidence

from .extract_keys_evidence import KeyedGroup


def verify_evidence(state: ReadingGenerationState) -> ReadingGenerationState:
    """Return a fresh state with paragraph-relative spans and feedback for R-22."""
    # R-20 rejects empty groups in live runs. A planner-only graph can pass
    # through with a blueprint but no questions or keys to verify.
    if not state.groups:
        return state
    blueprint = state.blueprint_slice or (state.plan.blueprint_slice if state.plan else [])
    if state.passage is None:
        raise ValueError("verify_evidence requires a passage")
    groups = [g for g in state.groups if isinstance(g, QuestionGroup)]
    if len(groups) != len(state.groups):
        # A checkpoint can contain R-19 drafts without keys yet. Report the
        # missing evidence to the graph instead of validating or aborting them.
        names = describe_items(state.groups)
        feedback = [
            f"[quote_in_paragraph] {names[q.id]}: no evidence yet, re-ask once"
            for group in state.groups
            if not isinstance(group, QuestionGroup)
            for q in group.questions
        ]
        return state.model_copy(
            update={"validation": SolverValidation(passed=False, feedback=feedback)}
        )

    # R-20 already re-asks once before setting evidence_not_found. Never make
    # another model call here or consume a section-level generation retry.
    reasked = frozenset(
        qid
        for group in groups
        if isinstance(group, KeyedGroup)
        for qid, entry in group.validation.items()
        if entry.get("error") == "evidence_not_found"
    )
    section = Section(
        state.exam_type, state.section_no, state.passage.texts, groups, blueprint, reasked
    )
    errors = validate_section(section)
    spans = section.spans
    updated = state.model_copy(deep=True)
    for group in updated.groups:
        if not isinstance(group, QuestionGroup):
            continue
        for question in group.questions:
            evidence = question.evidence
            if isinstance(evidence, TextEvidence) and question.id in spans:
                evidence.start_char, evidence.end_char = spans[question.id]
    updated.validation = SolverValidation(passed=not errors, feedback=errors)
    return updated
