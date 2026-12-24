"""Write the question groups of one Reading section (§R8 step 4, R-19).

The LLM writes one group per call, without answer keys or evidence (R-20 adds those). Code sets
ids, fixed options, word limits and reuse, and checks what the writer returned. Errors start
with a rule id in square brackets, as in ``question_bank``.
"""

import json
import logging
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from string import Template, ascii_uppercase
from typing import TYPE_CHECKING, Any, Self
from uuid import uuid4

from models import TypableText
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from reading_models import (
    DraftGroup,
    DraftQuestion,
    FactSheet,
    PassageDraft,
    ReadingGenerationState,
)

from listening_core.config import load_llm_settings
from listening_core.llm.client import StructuredLLM
from listening_core.llm.fake import FakeLLMClient
from listening_core.schemas.question_bank import (
    MIN_EXTRA_HEADINGS,
    NOT_GIVEN_OPTION_KEYS,
    READING_TYPES,
    TEMPLATE_PLACEHOLDER,
    Option,
    QuestionType,
    WordLimit,
    is_choice_answer,
    is_text_answer,
)
from listening_core.schemas.reading import Passage

if TYPE_CHECKING:
    from generate_questions import MAX_WRITER_ATTEMPTS, QuestionGenerationError, copied_ngrams
    from write_script import _strip_front_matter
else:
    from nodes.generate_questions import (
        MAX_WRITER_ATTEMPTS,
        QuestionGenerationError,
        copied_ngrams,
    )
    from nodes.write_script import _strip_front_matter

logger = logging.getLogger(__name__)

PROMPTS = Path(__file__).resolve().parents[2] / "prompts" / "reading"
TEMPERATURE = 0.4  # §R9: questions
MAX_TOKENS = 4000
MAX_SECTION_QUESTIONS = 14  # §R2: 13 / 13 / 14
DEFAULT_WORD_LIMIT = WordLimit(max_words=2, allow_number=True)

_T = QuestionType
_COMPLETION = (
    _T.SENTENCE_COMPLETION,
    _T.SUMMARY_COMPLETION,
    _T.NOTE_COMPLETION,
    _T.TABLE_COMPLETION,
    _T.FLOW_CHART_COMPLETION,
    _T.SHORT_ANSWER,
    _T.SUMMARY_COMPLETION_BANK,
)
# type -> (prompt file, key of the question prompt). TODO(R-45): diagram_label_completion.
FAMILIES: dict[QuestionType, tuple[str, str]] = {
    _T.TRUE_FALSE_NOT_GIVEN: ("qgen_tfng", "statement"),
    _T.YES_NO_NOT_GIVEN: ("qgen_tfng", "statement"),
    _T.MCQ_SINGLE: ("qgen_mcq", "stem"),
    _T.MCQ_MULTI: ("qgen_mcq", "stem"),
    _T.MATCHING_HEADINGS: ("qgen_matching_headings", "item"),
    _T.MATCHING_INFORMATION: ("qgen_matching_other", "item"),
    _T.MATCHING_FEATURES: ("qgen_matching_other", "item"),
    _T.MATCHING_SENTENCE_ENDINGS: ("qgen_matching_other", "item"),
    **dict.fromkeys(_COMPLETION, ("qgen_completion", "label")),
}
_TEMPLATE_TYPES = frozenset(_COMPLETION) - {_T.SENTENCE_COMPLETION, _T.SHORT_ANSWER}
_OPTION_TEXTS = {"TRUE": "True", "FALSE": "False", "YES": "Yes", "NO": "No"}
_MCQ_OPTIONS = {_T.MCQ_SINGLE: (3, 4), _T.MCQ_MULTI: (5, 7)}  # §R8 [mcq_options]
_UNITS = ("", "i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix")
_ROMAN = [ten + unit for ten in ("", "x") for unit in _UNITS][1:]  # i to xix
_NUMBER_WORDS = ("ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GroupRequest(_Strict):
    """One entry of the blueprint slice."""

    type: QuestionType
    count: int = Field(ge=1, le=MAX_SECTION_QUESTIONS)
    word_limit: WordLimit | None = None  # completion types; DEFAULT_WORD_LIMIT when missing

    @field_validator("type")
    @classmethod
    def _has_a_prompt(cls, value: QuestionType) -> QuestionType:
        if value not in FAMILIES:
            kind = "has no prompt yet (R-45)" if value in READING_TYPES else "is not a Reading type"
            raise ValueError(f"[reading_question_type] {value} {kind}")
        return value


class GeneratedQuestion(_Strict):
    prompt: dict[str, TypableText]


class GeneratedGroup(_Strict):
    """What the writer returns. Rules that need nothing but the group are checked here, so the
    LLM wrapper can ask for one repair; the others are in ``_request_errors``."""

    type: QuestionType
    instructions: TypableText = Field(min_length=1)
    options: list[Option] | None = None
    # {{Q:k}} marks the k-th question of the group; code replaces k with the question id.
    template: str | None = None
    allow_reuse: bool = False
    questions: list[GeneratedQuestion] = Field(min_length=1)

    @model_validator(mode="after")
    def _check(self) -> Self:
        errors = [*_prompt_errors(self), *_template_errors(self), *_option_errors(self)]
        if errors:
            raise ValueError("; ".join(errors))
        return self


# --------------------------------------------------------------------------- checks


def _prompt_errors(group: GeneratedGroup) -> list[str]:
    key = FAMILIES[group.type][1] if group.type in FAMILIES else ""
    prompts = [question.prompt for question in group.questions]
    if any(set(prompt) != {key} or not prompt[key].strip() for prompt in prompts):
        return [f"[question_prompt] every {group.type} prompt must be {{{key!r}: text}}"]
    if group.type == _T.MCQ_MULTI and len({" ".join(p[key].split()) for p in prompts}) > 1:
        return ["[mcq_multi_stem] all questions of an mcq_multi group share one stem"]
    return []


def _template_errors(group: GeneratedGroup) -> list[str]:
    if group.type not in _TEMPLATE_TYPES:
        return [f"[template_unused] {group.type} has no template"] if group.template else []
    found = [ref.strip() for ref in TEMPLATE_PLACEHOLDER.findall(group.template or "")]
    expected = [str(k) for k in range(1, len(group.questions) + 1)]
    if found != expected:
        return [f"[template_placeholder_ref] template needs gaps {expected} in order, got {found}"]
    if not TEMPLATE_PLACEHOLDER.sub("", group.template or "").strip():
        return ["[template_text] the template needs words around its gaps"]
    return []


def _option_errors(group: GeneratedGroup) -> list[str]:
    kind, count = group.type, len(group.questions)
    options = group.options or []
    keys = [option.key for option in options]
    if kind in NOT_GIVEN_OPTION_KEYS:  # code sets them; other keys mean another kind of question
        expected = NOT_GIVEN_OPTION_KEYS[kind]
        if options and set(keys) != expected:
            return [f"[tfng_options] {kind} options must be {sorted(expected)}, got {keys}"]
        return []
    if kind == _T.MATCHING_INFORMATION:  # code sets the paragraph labels
        return []
    if not is_choice_answer(kind):
        return [f"[text_no_options] {kind} has no options"] if options else []
    if not options:
        return [f"[choice_options_required] {kind} groups require options"]
    errors = []
    names = _ROMAN if kind == _T.MATCHING_HEADINGS else list(ascii_uppercase)
    if keys != names[: len(keys)]:
        errors.append(f"[option_keys] option keys must be {names[0]}, {names[1]} ..., got {keys}")
    texts = [" ".join(option.text.casefold().split()) for option in options]
    if "" in texts or len(set(texts)) != len(texts):
        errors.append("[option_texts_unique] every option needs its own text")
    if kind in _MCQ_OPTIONS:
        low, high = _MCQ_OPTIONS[kind]
        if not low <= len(options) <= high:
            errors.append(f"[mcq_options] {kind} needs {low}-{high} options, got {len(options)}")
    elif kind == _T.MATCHING_HEADINGS:
        if len(options) < count + MIN_EXTRA_HEADINGS:
            errors.append(
                f"[matching_headings_extra] {count} items need at least "
                f"{count + MIN_EXTRA_HEADINGS} headings, got {len(options)}"
            )
    elif len(options) <= count and not (kind == _T.MATCHING_FEATURES and group.allow_reuse):
        errors.append(f"[extra_options] {count} items need more than {len(options)} options")
    return errors


def _request_errors(
    group: GeneratedGroup, request: GroupRequest, passage: PassageDraft
) -> list[str]:
    """Rules that compare the group with the blueprint and the passage."""
    if group.type != request.type:
        return [f"[question_type_matches_group] expected {request.type}, got {group.type}"]
    if len(group.questions) != request.count:
        got = len(group.questions)
        return [f"[question_count] expected {request.count} questions, got {got}"]
    errors = []
    limit = _word_limit(request)
    # The lookahead refuses "AND/OR A NUMBER" after a limit that does not allow a number.
    if limit and not re.search(
        rf"\b{re.escape(limit_text(limit))}\b(?!\s+(?:AND/OR|AND|OR)\s+A\s+NUMBER)",
        " ".join(group.instructions.upper().split()),
    ):
        errors.append(f"[word_limit_text] the instructions must say {limit_text(limit)!r}")
    if group.type == _T.MATCHING_HEADINGS:
        items = [question.prompt["item"].strip() for question in group.questions]
        allowed = {f"Paragraph {label}" for label in _labels(passage)}
        if len(set(items)) != len(items) or not set(items) <= allowed:
            errors.append(
                f"[headings_distractors] items must be different paragraphs of the passage "
                f"({', '.join(sorted(allowed))}), got {items}"
            )
    source = "\n".join(p.text for text in passage.texts for p in text.paragraphs)
    written = [
        group.instructions,
        *(value for question in group.questions for value in question.prompt.values()),
        *(option.text for option in group.options or []),
        *TEMPLATE_PLACEHOLDER.split(group.template or "")[::2],
    ]
    errors += [
        f"[no_verbatim_copy] paraphrase the copied words {run!r}"
        for text in written
        for run in copied_ngrams(text, source)
    ]
    return errors


# --------------------------------------------------------------------------- building


def _labels(passage: PassageDraft) -> list[str]:
    return [paragraph.label for text in passage.texts for paragraph in text.paragraphs]


def _word_limit(request: GroupRequest) -> WordLimit | None:
    if not is_text_answer(request.type):
        return None
    return request.word_limit or DEFAULT_WORD_LIMIT


def limit_text(limit: WordLimit) -> str:
    """The IELTS wording of a word limit, e.g. ``NO MORE THAN TWO WORDS AND/OR A NUMBER``."""
    number = " AND/OR A NUMBER" if limit.allow_number else ""
    if limit.max_words == 1:
        return f"ONE WORD{number or ' ONLY'}"
    words = (
        _NUMBER_WORDS[limit.max_words]
        if limit.max_words < len(_NUMBER_WORDS)
        else str(limit.max_words)
    )
    return f"NO MORE THAN {words} WORDS{number}"


def _to_draft(
    group: GeneratedGroup, request: GroupRequest, passage: PassageDraft, versions: dict[str, int]
) -> DraftGroup:
    kind = group.type
    options, allow_reuse = group.options, False
    if kind in NOT_GIVEN_OPTION_KEYS:
        first = ("TRUE", "FALSE") if kind == _T.TRUE_FALSE_NOT_GIVEN else ("YES", "NO")
        options = [Option(key=key, text=_OPTION_TEXTS[key]) for key in first]
        options.append(Option(key="NOT_GIVEN", text="Not given"))
    elif kind == _T.MATCHING_INFORMATION:
        options = [Option(key=k, text=f"Paragraph {k}") for k in _labels(passage)]
        allow_reuse = True  # §R2
    elif kind == _T.MATCHING_FEATURES:
        allow_reuse = group.allow_reuse  # as the instructions say
    questions = [
        DraftQuestion(
            id=uuid4(), type=kind, prompt={k: v.strip() for k, v in question.prompt.items()}
        )
        for question in group.questions
    ]
    template = group.template and TEMPLATE_PLACEHOLDER.sub(
        lambda match: f"{{{{Q:{questions[int(match.group(1)) - 1].id}}}}}", group.template
    )
    return DraftGroup(
        id=uuid4(),
        type=kind,
        instructions=group.instructions.strip(),
        word_limit=_word_limit(request),
        options=options or None,
        n_correct=request.count if kind == _T.MCQ_MULTI else None,
        allow_reuse=allow_reuse,
        template=template or None,
        questions=questions,
        prompt_versions=versions,
    )


# --------------------------------------------------------------------------- generation


def single_groups(slice_: Sequence[Mapping[str, Any]]) -> list[GroupRequest]:
    """The blueprint slice as one request per group: ``mcq_single`` has one question per group
    and ``mcq_multi`` two (one group of three when the count is odd); others stay whole."""
    requests: list[GroupRequest] = []
    for item in slice_:
        request = GroupRequest.model_validate(item)
        sizes = [request.count]
        if request.type == _T.MCQ_SINGLE:
            sizes = [1] * request.count
        elif request.type == _T.MCQ_MULTI:
            if request.count < 2:
                raise ValueError("[mcq_multi_n_correct] mcq_multi needs a count of at least 2")
            odd = request.count % 2
            sizes = [2] * (request.count // 2 - odd) + [3] * odd
        requests += [request.model_copy(update={"count": size}) for size in sizes]
    if sum(request.count for request in requests) > MAX_SECTION_QUESTIONS:
        raise ValueError(f"[question_count] a section has at most {MAX_SECTION_QUESTIONS}")
    return requests


def _describe(groups: Sequence[DraftGroup]) -> str:
    lines = [
        f"- {group.type.value}: {' / '.join(question.prompt.values())}"
        for group in groups
        for question in group.questions
    ]
    return "\n".join(lines) or "None."


def _write_group(
    llm: StructuredLLM,
    request: GroupRequest,
    *,
    state: ReadingGenerationState,
    passage: PassageDraft,
    fact_sheet: FactSheet,
    previous: Sequence[DraftGroup],
    feedback: str,
    model: str,
) -> DraftGroup:
    name = FAMILIES[request.type][0]
    filename = f"{name}.v1.md"
    body, version = _strip_front_matter((PROMPTS / filename).read_text(encoding="utf-8"), filename)
    system, user = body.split("<!-- user-prompt -->")
    limit = _word_limit(request)
    title = passage.title if isinstance(passage, Passage) else state.topic
    texts = [text.model_dump() for text in passage.texts]
    inputs = {
        "exam_type": state.exam_type,
        "question_type": request.type.value,
        "question_count": request.count,
        "first_question_number": 1 + sum(len(group.questions) for group in previous),
        "word_limit": limit_text(limit) if limit else "(does not apply)",
        "passage": json.dumps({"title": title, "texts": texts}, ensure_ascii=False),
        "fact_sheet": fact_sheet.model_dump_json(),
        "previous_questions": _describe(previous),
    }
    errors: list[str] = []
    notes = feedback
    for _ in range(MAX_WRITER_ATTEMPTS):
        group = llm.generate_structured(
            GeneratedGroup,
            system.strip(),
            Template(user).substitute(inputs, validator_feedback=notes or "None.").strip(),
            model=model,
            temperature=TEMPERATURE,
            max_tokens=MAX_TOKENS,
        )
        errors = _request_errors(group, request, passage)
        if not errors:
            return _to_draft(group, request, passage, {name: version})
        logger.info("%s group rejected: %s", request.type, "; ".join(errors))
        broken = "\n".join(f"- {error}" for error in errors)
        notes = (
            f"{feedback}\nYour last answer broke these rules:\n{broken}\n"
            f"Your last answer:\n{group.model_dump_json(exclude_none=True)}"
        ).strip()
    raise QuestionGenerationError(request.type, errors)


def generate_questions(
    state: ReadingGenerationState, *, llm: StructuredLLM
) -> ReadingGenerationState:
    """Write every group of the blueprint slice, in order, and put them in ``state.groups``."""
    blueprint = state.blueprint_slice or (state.plan.blueprint_slice if state.plan else [])
    if not blueprint and isinstance(llm, FakeLLMClient):
        return state  # fake runs without a plan (R-14, R-17)
    if state.passage is None or state.fact_sheet is None or not blueprint:
        raise ValueError("generate_questions requires a passage, a fact sheet and a blueprint")
    feedback = ""
    if state.retry_count > 0 and state.validation is not None:
        feedback = "\n".join(f"- {line}" for line in state.validation.feedback)
    model = load_llm_settings().model_generator
    groups: list[DraftGroup] = []
    for request in single_groups(blueprint):
        groups.append(
            _write_group(
                llm,
                request,
                state=state,
                passage=state.passage,
                fact_sheet=state.fact_sheet,
                previous=groups,
                feedback=feedback,
                model=model,
            )
        )
    return state.model_copy(update={"groups": groups})
