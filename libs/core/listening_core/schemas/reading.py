"""Reading schemas: passages, sections, tests and explanations (MASTER_CONTEXT_READING §R5).

Validation errors start with a rule id in square brackets, as in ``question_bank``.
"""

from string import ascii_uppercase
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from listening_core.schemas.feedback import ErrorTag
from listening_core.schemas.question_bank import (
    QuestionGroup,
    TextEvidence,
    check_unique_numbers,
)

ExamType = Literal["academic", "general"]

SECTION_NUMBERS = [1, 2, 3]
# General Training: how many texts each section may have (§R5). Academic always has one.
GENERAL_TEXT_COUNTS: dict[int, tuple[int, ...]] = {1: (2, 3), 2: (2,), 3: (1,)}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Paragraph(_Strict):
    label: str  # "A", "B", ... unique inside the passage
    text: str


class PassageText(_Strict):
    heading: str | None
    paragraphs: list[Paragraph]


class PassagePublic(_Strict):
    """What the learner receives: no topic and no difficulty."""

    id: UUID
    section_no: int
    title: str
    texts: list[PassageText]
    glossary: dict[str, str] | None


class Passage(_Strict):
    """Everything the learner reads in one section: one long text or several short ones."""

    id: UUID
    exam_type: ExamType
    section_no: int = Field(ge=1, le=3)
    title: str
    topic: str
    texts: list[PassageText]
    word_count: int = Field(ge=0)
    difficulty: int = Field(default=3, ge=1, le=5)
    glossary: dict[str, str] | None = None

    @model_validator(mode="after")
    def _validate_passage(self) -> Self:
        allowed = (1,) if self.exam_type == "academic" else GENERAL_TEXT_COUNTS[self.section_no]
        if len(self.texts) not in allowed:
            raise ValueError(
                f"[gt_text_counts] {self.exam_type} section {self.section_no} needs "
                f"{' or '.join(map(str, allowed))} text(s), got {len(self.texts)}"
            )
        labels = [p.label for text in self.texts for p in text.paragraphs]
        if not labels or labels != list(ascii_uppercase[: len(labels)]):
            raise ValueError(
                "[paragraph_labels] paragraph labels must be A, B, C ... without gaps or "
                f"repeats across all texts of the passage, got {labels}"
            )
        return self

    def to_public(self) -> PassagePublic:
        return PassagePublic(
            id=self.id,
            section_no=self.section_no,
            title=self.title,
            texts=self.texts,
            glossary=self.glossary,
        )


class ReadingSectionContent(_Strict):
    """One Reading section (1..3): a passage and its question groups."""

    section_no: int = Field(ge=1, le=3)
    instructions: str
    passage: Passage
    groups: list[QuestionGroup]

    @model_validator(mode="after")
    def _validate_section(self) -> Self:
        if self.passage.section_no != self.section_no:
            raise ValueError(
                f"[passage_section_match] section {self.section_no} has a passage written for "
                f"section {self.passage.section_no}"
            )
        questions = [q for g in self.groups for q in g.questions]
        audio = [str(q.id) for q in questions if not isinstance(q.evidence, TextEvidence)]
        if audio:
            raise ValueError(
                f"[evidence_kind] Reading questions must use text evidence, not audio: {audio}"
            )
        check_unique_numbers(questions)
        return self


class ReadingTestContent(_Strict):
    """A full Reading test: sections 1, 2 and 3 of one exam type, in order."""

    title: str
    exam_type: ExamType
    sections: list[ReadingSectionContent]

    @model_validator(mode="after")
    def _validate_test(self) -> Self:
        if len(self.sections) != len(SECTION_NUMBERS):
            raise ValueError(
                f"[reading_three_sections] a Reading test has exactly {len(SECTION_NUMBERS)} "
                f"sections, got {len(self.sections)}"
            )
        section_nos = [s.section_no for s in self.sections]
        if section_nos != SECTION_NUMBERS:
            raise ValueError(
                f"[reading_section_numbers] sections must be {SECTION_NUMBERS} in order, "
                f"got {section_nos}"
            )
        wrong = [s.section_no for s in self.sections if s.passage.exam_type != self.exam_type]
        if wrong:
            raise ValueError(
                f"[passage_exam_type_match] passages of sections {wrong} are not {self.exam_type}"
            )
        check_unique_numbers(q for s in self.sections for g in s.groups for q in g.questions)
        return self


class ReadingExplanation(_Strict):
    """LLM output after submit (§R10); the Listening counterpart is ``Explanation``."""

    why_wrong: str
    where_in_passage: str
    tip: str
    error_tag: ErrorTag
