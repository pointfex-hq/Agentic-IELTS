"""Generate one Reading passage and retry once with deterministic feedback."""

from pathlib import Path
from string import Template
from typing import TYPE_CHECKING

from reading_models import PassageDraft, ReadingGenerationState

from listening_core.config import load_llm_settings
from listening_core.llm.client import StructuredLLM
from listening_core.llm.fake import FakeLLMClient
from listening_core.reading.passage_rules import word_range

from .check_passage import PassageCheckError, check_passage

if TYPE_CHECKING:
    from write_script import _strip_front_matter
else:
    from nodes.write_script import _strip_front_matter

PROMPTS = Path(__file__).resolve().parents[2] / "prompts" / "reading"


def write_passage(state: ReadingGenerationState, *, llm: StructuredLLM) -> ReadingGenerationState:
    plan, sheet = state.plan, state.fact_sheet
    if plan is None and sheet is None and isinstance(llm, FakeLLMClient):
        return state  # Preserve R-14's fake CLI while plan_passage is a stub.
    if plan is None or sheet is None:
        raise ValueError("write_passage requires a plan and fact sheet")
    filename = f"passage_{state.exam_type}_s{state.section_no}.v1.md"
    path = PROMPTS / filename
    content = path.read_text(encoding="utf-8")
    body, version = _strip_front_matter(content, filename)
    system, user = body.split("<!-- user-prompt -->")
    low, high = word_range(state.exam_type, state.section_no)
    labels = (
        "ABCDEFGHI"
        if state.exam_type == "academic"
        else ("ABCDEFGH" if state.section_no == 1 else "ABCDEFG")
    )
    model = load_llm_settings().model_generator
    feedback = "None."
    for attempt in range(2):
        message = Template(user).substitute(
            exam_type=state.exam_type,
            section_no=state.section_no,
            topic=state.topic or plan.topic,
            genre=plan.genre,
            word_target_min=low,
            word_target_max=high,
            paragraph_labels=", ".join(labels),
            words_per_paragraph=high // len(labels),
            fact_sheet=sheet.model_dump_json(),
            retry_feedback=feedback,
        )
        draft = llm.generate_structured(
            PassageDraft,
            system.strip(),
            message.strip(),
            model=model,
            temperature=0.8,
            max_tokens=6000,
        )
        try:
            return check_passage(
                state.model_copy(update={"passage": draft}), prompt_version=version
            )
        except PassageCheckError as exc:
            if attempt:
                raise
            feedback = "\n".join([*exc.errors, "Previous draft:", draft.model_dump_json()])
    raise AssertionError("unreachable")
