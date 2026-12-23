"""Deterministic passage validation and conversion to the R-02 schema."""

from uuid import NAMESPACE_URL, uuid5

from reading_models import PassageDraft, ReadingGenerationState

from listening_core.reading.passage_rules import passage_errors, word_count
from listening_core.schemas.reading import Passage


class PassageCheckError(ValueError):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("\n".join(errors))


class CheckedPassage(Passage, PassageDraft):
    """A Passage compatible with R-14's draft channel, including writer provenance."""

    prompt_version: int | None = None


def check_passage(
    state: ReadingGenerationState, *, prompt_version: int | None = None
) -> ReadingGenerationState:
    draft, sheet = state.passage, state.fact_sheet
    if draft is None and sheet is None and state.plan is None:
        return state  # R-14's unplanned stub run.
    if draft is None or sheet is None:
        raise ValueError("check_passage requires a passage and fact sheet")
    errors = passage_errors(
        draft.texts,
        exam_type=state.exam_type,
        section_no=state.section_no,
        forbidden_terms=sheet.forbidden_terms,
        facts=[*(claim.text for claim in sheet.claims), *sheet.planned_absent],
    )
    if errors:
        raise PassageCheckError(errors)
    topic = state.topic or (state.plan.topic if state.plan else "")
    # Stable across validation, retries and checkpoint resume. No database access.
    content = PassageDraft(texts=draft.texts).model_dump_json()
    key = f"reading/{state.exam_type}/{state.section_no}/{topic}/{content}"
    passage = CheckedPassage(
        id=uuid5(NAMESPACE_URL, key),
        exam_type=state.exam_type,
        section_no=state.section_no,
        title=topic,
        topic=topic,
        texts=draft.texts,
        word_count=word_count(draft.texts),
        prompt_version=draft.prompt_version
        if isinstance(draft, CheckedPassage)
        else prompt_version,
    )
    return state.model_copy(update={"passage": passage})
