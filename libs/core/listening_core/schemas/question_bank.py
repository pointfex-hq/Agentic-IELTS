"""Question Bank schemas: the single source of truth for questions (MASTER_CONTEXT §4, §6;
MASTER_CONTEXT_READING §R2, §R5).

Validation errors start with a rule id in square brackets, e.g. ``[evidence_order]``,
so callers (pipeline validator, review tool, tests) can tell which rule was broken.
"""

import re
from collections import Counter
from collections.abc import Iterable
from enum import StrEnum
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class QuestionType(StrEnum):
    FORM_COMPLETION = "form_completion"
    NOTE_COMPLETION = "note_completion"
    TABLE_COMPLETION = "table_completion"
    FLOW_CHART_COMPLETION = "flow_chart_completion"
    SUMMARY_COMPLETION = "summary_completion"
    SENTENCE_COMPLETION = "sentence_completion"
    SHORT_ANSWER = "short_answer"
    MCQ_SINGLE = "mcq_single"
    MCQ_MULTI = "mcq_multi"
    MATCHING = "matching"
    MAP_LABELLING = "map_labelling"
    PLAN_LABELLING = "plan_labelling"
    DIAGRAM_LABELLING = "diagram_labelling"
    # Reading only (§R2)
    TRUE_FALSE_NOT_GIVEN = "true_false_not_given"
    YES_NO_NOT_GIVEN = "yes_no_not_given"
    MATCHING_HEADINGS = "matching_headings"
    MATCHING_INFORMATION = "matching_information"
    MATCHING_FEATURES = "matching_features"
    MATCHING_SENTENCE_ENDINGS = "matching_sentence_endings"
    SUMMARY_COMPLETION_BANK = "summary_completion_bank"
    DIAGRAM_LABEL_COMPLETION = "diagram_label_completion"


TEXT_ANSWER_TYPES: frozenset[QuestionType] = frozenset(
    {
        QuestionType.FORM_COMPLETION,
        QuestionType.NOTE_COMPLETION,
        QuestionType.TABLE_COMPLETION,
        QuestionType.FLOW_CHART_COMPLETION,
        QuestionType.SUMMARY_COMPLETION,
        QuestionType.SENTENCE_COMPLETION,
        QuestionType.SHORT_ANSWER,
        QuestionType.DIAGRAM_LABEL_COMPLETION,
    }
)
LABELLING_TYPES: frozenset[QuestionType] = frozenset(
    {
        QuestionType.MAP_LABELLING,
        QuestionType.PLAN_LABELLING,
        QuestionType.DIAGRAM_LABELLING,
    }
)
MATCHING_TYPES: frozenset[QuestionType] = frozenset(
    {
        QuestionType.MATCHING,
        QuestionType.MATCHING_HEADINGS,
        QuestionType.MATCHING_INFORMATION,
        QuestionType.MATCHING_FEATURES,
        QuestionType.MATCHING_SENTENCE_ENDINGS,
    }
)
CHOICE_ANSWER_TYPES: frozenset[QuestionType] = (
    frozenset(
        {
            QuestionType.MCQ_SINGLE,
            QuestionType.MCQ_MULTI,
            QuestionType.TRUE_FALSE_NOT_GIVEN,
            QuestionType.YES_NO_NOT_GIVEN,
            QuestionType.SUMMARY_COMPLETION_BANK,
        }
    )
    | MATCHING_TYPES
    | LABELLING_TYPES
)

# Types a Listening test may use (§4) and types a Reading test may use (§R2). Some are in both.
_READING_ONLY_TYPES: frozenset[QuestionType] = frozenset(
    {
        QuestionType.TRUE_FALSE_NOT_GIVEN,
        QuestionType.YES_NO_NOT_GIVEN,
        QuestionType.SUMMARY_COMPLETION_BANK,
        QuestionType.DIAGRAM_LABEL_COMPLETION,
    }
) | (MATCHING_TYPES - {QuestionType.MATCHING})
LISTENING_TYPES: frozenset[QuestionType] = frozenset(QuestionType) - _READING_ONLY_TYPES
READING_TYPES: frozenset[QuestionType] = frozenset(QuestionType) - (
    LABELLING_TYPES | {QuestionType.FORM_COMPLETION, QuestionType.MATCHING}
)

# The exact option keys of the two "not given" types (§R2).
NOT_GIVEN_OPTION_KEYS: dict[QuestionType, frozenset[str]] = {
    QuestionType.TRUE_FALSE_NOT_GIVEN: frozenset({"TRUE", "FALSE", "NOT_GIVEN"}),
    QuestionType.YES_NO_NOT_GIVEN: frozenset({"YES", "NO", "NOT_GIVEN"}),
}
MIN_EXTRA_HEADINGS = 2

MIN_QUESTION_NUMBER = 1
MAX_QUESTION_NUMBER = 40

# {{Q:<question_id>}} placeholders inside a group template.
TEMPLATE_PLACEHOLDER = re.compile(r"\{\{Q:([^{}]*)\}\}")

QuestionStatus = Literal["draft", "validated", "approved", "rejected"]


def is_text_answer(question_type: QuestionType) -> bool:
    return question_type in TEXT_ANSWER_TYPES


def is_choice_answer(question_type: QuestionType) -> bool:
    return question_type in CHOICE_ANSWER_TYPES


def check_unique_numbers(questions: Iterable["Question"]) -> None:
    numbers = [q.number for q in questions if q.number is not None]
    duplicates = sorted(n for n, count in Counter(numbers).items() if count > 1)
    if duplicates:
        raise ValueError(f"[unique_question_numbers] duplicate question numbers: {duplicates}")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Evidence(_Strict):
    start_s: float = Field(ge=0)
    end_s: float
    quote: str  # must appear in the transcript; verified by code elsewhere (L-15)

    @model_validator(mode="after")
    def _start_before_end(self) -> Self:
        if not self.start_s < self.end_s:
            raise ValueError(
                f"[evidence_order] evidence.start_s ({self.start_s}) must be less than "
                f"evidence.end_s ({self.end_s})"
            )
        return self


class TextEvidence(_Strict):
    """Where a Reading passage proves the answer (§R5). Code sets the offsets, never an LLM."""

    paragraph: str  # label, e.g. "C"
    start_char: int = Field(ge=0)  # offset inside that paragraph's text
    end_char: int
    quote: str  # must appear in the paragraph; verified by code elsewhere (R-21)
    # TRUE/YES -> supports, FALSE/NO -> contradicts, NOT_GIVEN -> anchor, other types -> supports
    role: Literal["supports", "contradicts", "anchor"]

    @model_validator(mode="after")
    def _start_before_end(self) -> Self:
        if not self.start_char < self.end_char:
            raise ValueError(
                f"[evidence_order] evidence.start_char ({self.start_char}) must be less than "
                f"evidence.end_char ({self.end_char})"
            )
        return self


class WordLimit(_Strict):
    max_words: int = Field(ge=1)  # e.g. 2 for "NO MORE THAN TWO WORDS"
    allow_number: bool = False  # "AND/OR A NUMBER"


class Option(_Strict):
    key: str = Field(min_length=1)  # "A", "B", ...
    text: str


class QuestionPublic(_Strict):
    """Question as served before submit. Never contains answers or evidence (§6, §13)."""

    id: UUID
    number: int | None
    type: QuestionType
    prompt: dict[str, Any]


class Question(_Strict):
    id: UUID
    number: int | None = Field(ge=MIN_QUESTION_NUMBER, le=MAX_QUESTION_NUMBER)
    type: QuestionType
    # text types: {"label": ...}; mcq: {"stem": ...}; matching/labelling: {"item": ...}
    prompt: dict[str, Any]
    # text: the canonical string; choice: option key
    correct_answer: str | list[str]
    # text types only; includes correct_answer; all valid surface forms
    accepted_answers: list[str] = []
    evidence: Evidence | TextEvidence  # audio (Listening) or passage text (Reading)
    distractor_note: str | None = None
    difficulty: int = Field(default=3, ge=1, le=5)
    status: QuestionStatus = "draft"

    @model_validator(mode="after")
    def _answer_shape(self) -> Self:
        if is_text_answer(self.type):
            if not isinstance(self.correct_answer, str):
                raise ValueError(
                    f"[text_correct_answer] question {self.id}: text-answer correct_answer "
                    "must be a single string"
                )
            if self.correct_answer not in self.accepted_answers:
                raise ValueError(
                    f"[correct_answer_in_accepted] question {self.id}: correct_answer "
                    f"{self.correct_answer!r} must be listed in accepted_answers"
                )
        elif self.accepted_answers:
            raise ValueError(
                f"[choice_no_accepted_answers] question {self.id}: accepted_answers is only "
                "used by text-answer types"
            )
        return self

    def correct_keys(self) -> list[str]:
        """Correct answer as a list (choice types may store one key or a list of keys)."""
        if isinstance(self.correct_answer, str):
            return [self.correct_answer]
        return list(self.correct_answer)

    def to_public(self) -> QuestionPublic:
        return QuestionPublic(id=self.id, number=self.number, type=self.type, prompt=self.prompt)


class GroupPublic(_Strict):
    """Question group as served before submit (§6). Contains only QuestionPublic items."""

    id: UUID
    type: QuestionType
    instructions: str
    word_limit: WordLimit | None
    options: list[Option] | None
    n_correct: int | None
    allow_reuse: bool
    image_key: str | None
    template: str | None
    questions: list[QuestionPublic]


class QuestionGroup(_Strict):
    id: UUID
    type: QuestionType
    instructions: str
    word_limit: WordLimit | None  # required for text-answer types
    options: list[Option] | None  # required for choice-answer types
    n_correct: int | None  # mcq_multi: how many options are correct (>= 2)
    allow_reuse: bool = False  # matching: may an option be used twice
    image_key: str | None  # map/plan/diagram labelling
    # form/note/table/flow_chart/summary: markdown with {{Q:<question_id>}} placeholders
    template: str | None
    questions: list[Question]

    @model_validator(mode="after")
    def _validate_group(self) -> Self:
        self._check_question_types()
        check_unique_numbers(self.questions)
        if is_text_answer(self.type):
            self._check_text_group()
        else:
            self._check_choice_group()
        if self.type == QuestionType.MCQ_MULTI:
            self._check_mcq_multi()
        needs_image = self.type in LABELLING_TYPES | {QuestionType.DIAGRAM_LABEL_COMPLETION}
        if needs_image and not self.image_key:
            raise ValueError(f"[labelling_image_key] {self.type} groups require image_key")
        if self.type in NOT_GIVEN_OPTION_KEYS:
            self._check_not_given_options()
        if self.type == QuestionType.MATCHING_HEADINGS:
            self._check_extra_headings()
        if self.type == QuestionType.SUMMARY_COMPLETION_BANK and not self.template:
            raise ValueError(f"[summary_bank_template] {self.type} groups require template")
        if self.template is not None:
            self._check_template()
        return self

    def _check_question_types(self) -> None:
        for q in self.questions:
            if q.type != self.type:
                raise ValueError(
                    f"[question_type_matches_group] question {q.id} has type {q.type} "
                    f"but its group has type {self.type}"
                )

    def _check_text_group(self) -> None:
        if self.word_limit is None:
            raise ValueError(f"[text_word_limit_required] {self.type} groups require word_limit")

    def _check_choice_group(self) -> None:
        if not self.options:
            raise ValueError(f"[choice_options_required] {self.type} groups require options")
        keys = [o.key for o in self.options]
        if len(set(keys)) != len(keys):
            raise ValueError(f"[option_keys_unique] option keys must be unique, got {keys}")
        for q in self.questions:
            invalid = [k for k in q.correct_keys() if k not in keys]
            if invalid:
                raise ValueError(
                    f"[correct_answer_valid_option] question {q.id}: correct_answer "
                    f"{invalid} is not an option key (valid keys: {keys})"
                )

    def _check_mcq_multi(self) -> None:
        if self.n_correct is None or self.n_correct < 2:
            raise ValueError(
                f"[mcq_multi_n_correct] mcq_multi requires n_correct >= 2, got {self.n_correct}"
            )
        if len(self.questions) != self.n_correct:
            raise ValueError(
                f"[mcq_multi_n_correct] mcq_multi with n_correct={self.n_correct} must have "
                f"exactly {self.n_correct} questions, got {len(self.questions)}"
            )
        answers = [k for q in self.questions for k in q.correct_keys()]
        if len(set(answers)) != len(answers):
            raise ValueError(
                f"[mcq_multi_distinct_answers] each mcq_multi slot needs a different correct "
                f"option, got {answers}"
            )

    def _check_not_given_options(self) -> None:
        expected = NOT_GIVEN_OPTION_KEYS[self.type]
        keys = [o.key for o in self.options or []]
        if set(keys) != expected:
            raise ValueError(
                f"[tfng_options] {self.type} options must be exactly {sorted(expected)}, got {keys}"
            )

    def _check_extra_headings(self) -> None:
        needed = len(self.questions) + MIN_EXTRA_HEADINGS
        if len(self.options or []) < needed:
            raise ValueError(
                f"[matching_headings_extra] {len(self.questions)} items need at least {needed} "
                f"headings, got {len(self.options or [])}"
            )

    def _check_template(self) -> None:
        assert self.template is not None
        question_ids = {q.id for q in self.questions}
        for raw in TEMPLATE_PLACEHOLDER.findall(self.template):
            try:
                ref = UUID(raw)
            except ValueError:
                ref = None
            if ref not in question_ids:
                raise ValueError(
                    f"[template_placeholder_ref] template placeholder {{{{Q:{raw}}}}} does not "
                    "reference a question in this group"
                )

    def to_public(self) -> GroupPublic:
        return GroupPublic(
            id=self.id,
            type=self.type,
            instructions=self.instructions,
            word_limit=self.word_limit,
            options=self.options,
            n_correct=self.n_correct,
            allow_reuse=self.allow_reuse,
            image_key=self.image_key,
            template=self.template,
            questions=[q.to_public() for q in self.questions],
        )


class SectionContent(_Strict):
    """One section (1..4) of a test with its question groups."""

    section_no: int = Field(ge=1, le=4)
    instructions: str
    groups: list[QuestionGroup]

    @model_validator(mode="after")
    def _unique_numbers(self) -> Self:
        check_unique_numbers(q for g in self.groups for q in g.questions)
        return self


class TestContent(_Strict):
    """Full test content: sections with groups and questions (numbers unique in 1..40)."""

    __test__ = False  # not a pytest test class

    title: str
    sections: list[SectionContent]

    @model_validator(mode="after")
    def _validate_test(self) -> Self:
        section_nos = [s.section_no for s in self.sections]
        if len(set(section_nos)) != len(section_nos):
            raise ValueError(f"[unique_section_numbers] duplicate section_no in {section_nos}")
        check_unique_numbers(q for s in self.sections for g in s.groups for q in g.questions)
        return self
