"""Answers and text evidence for the questions of one Reading section (§R8 step 5, R-20).

The LLM names the answer, a paragraph and an exact quote. Code sets everything that can be
computed: the option key as the group spells it, the offsets and the evidence role. An entry
that breaks a rule is asked for once more; if it is still wrong, the question stays ``draft``
with an entry in ``KeyedGroup.validation``. Errors start with a rule id in square brackets.
"""

import json
import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from string import Template
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

from models import TypableText, typable
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from reading_models import DraftGroup, DraftQuestion, PassageDraft, ReadingGenerationState

from listening_core.config import load_llm_settings
from listening_core.grading.normalize import normalize
from listening_core.llm.client import LLMOutputError, StructuredLLM
from listening_core.llm.fake import FakeLLMClient
from listening_core.llm.structured import describe_validation_error
from listening_core.schemas.question_bank import (
    MATCHING_TYPES,
    NOT_GIVEN_OPTION_KEYS,
    TEMPLATE_PLACEHOLDER,
    QuestionGroup,
    QuestionType,
    TextEvidence,
    is_text_answer,
)
from listening_core.schemas.reading import Passage

if TYPE_CHECKING:
    from extract_keys_evidence import EVIDENCE_NOT_FOUND, _exceeds_limit, is_fragment
    from write_script import _strip_front_matter
else:
    from nodes.extract_keys_evidence import EVIDENCE_NOT_FOUND, _exceeds_limit, is_fragment
    from nodes.write_script import _strip_front_matter

logger = logging.getLogger(__name__)

PROMPT = Path(__file__).resolve().parents[2] / "prompts" / "reading" / "keys_evidence.v1.md"
TEMPERATURE = 0.4  # §R9: questions
MAX_TOKENS = 4000
INVALID_KEY = "invalid_key"
_QUOTE_RULE = "[quote_in_paragraph]"

_T = QuestionType
Role = Literal["supports", "contradicts", "anchor"]
_ROLES: dict[str, Role] = {
    "TRUE": "supports",
    "YES": "supports",
    "FALSE": "contradicts",
    "NO": "contradicts",
}


class QuestionKey(BaseModel):
    """What the LLM returns for one question. Anything else it sends, such as offsets or a
    role, is ignored."""

    model_config = ConfigDict(extra="ignore")

    number: int
    correct_answer: TypableText
    accepted_answers: list[TypableText] = []
    paragraph: str
    quote: str  # not typable: it must match the passage character for character
    distractor_note: str | None = None
    difficulty: int = Field(ge=1, le=5)


class GroupKeys(BaseModel):
    model_config = ConfigDict(extra="ignore")

    questions: list[QuestionKey]


class KeyedGroup(QuestionGroup):
    """A complete group plus what the pipeline stores next to its questions, as in Listening."""

    # questions.validation (§5), only for questions that need attention:
    # {"error": "evidence_not_found" | "invalid_key", "message": ...} and/or {"notes": [...]}
    validation: dict[UUID, dict[str, Any]] = Field(default_factory=dict)
    prompt_versions: dict[str, int] = Field(default_factory=dict)  # questions.prompt_versions (§5)


# TODO(R-21): replace when merged (find_quote in listening_core.reading.quotes).
def locate_quote(paragraph_text: str, quote: str) -> tuple[int, int] | None:
    """Start (inclusive) and end (exclusive) of the quote inside this paragraph's text."""
    start = paragraph_text.find(quote) if quote else -1
    return None if start < 0 else (start, start + len(quote))


# --------------------------------------------------------------------------- checks


def _errors(
    draft: DraftGroup, keys: Mapping[int, QuestionKey], paragraphs: Mapping[str, str]
) -> dict[int, list[str]]:
    """What is wrong with each question's entry; questions without errors are left out."""
    found: dict[int, list[str]] = {}
    used: dict[str, int] = {}
    distinct = draft.type == _T.MCQ_MULTI or (
        not draft.allow_reuse and draft.type in MATCHING_TYPES | {_T.SUMMARY_COMPLETION_BANK}
    )
    for number, question in enumerate(draft.questions, start=1):
        key = keys.get(number)
        if key is None:
            found[number] = ["[key_missing] return exactly one valid entry for this question"]
            continue
        errors = _quote_errors(draft, question, key, paragraphs)
        if is_text_answer(draft.type):
            errors += _text_errors(draft, question, key, paragraphs)
        elif (option := _option_key(draft, key)) is None:
            valid = ", ".join(o.key for o in draft.options or [])
            errors.append(
                f"[correct_answer_valid_option] {key.correct_answer!r} is not one of {valid}"
            )
        elif distinct and option in used:
            errors.append(
                f"[distinct_answers] {option!r} is already the answer to question {used[option]}"
            )
        else:
            used[option] = number
            if option == "NOT_GIVEN" and not (key.distractor_note or "").strip():
                errors.append(
                    "[evidence_role] distractor_note must say what the passage does not state"
                )
        if errors:
            found[number] = errors
    return found


def _quote_errors(
    draft: DraftGroup, question: DraftQuestion, key: QuestionKey, paragraphs: Mapping[str, str]
) -> list[str]:
    label, quote = _label(key), key.quote.strip()
    if locate_quote(paragraphs.get(label, ""), quote) is None:
        errors = [f"{_QUOTE_RULE} {quote!r} is not in paragraph {label!r} word for word"]
        errors += [
            f"the quote is in paragraph {other}"
            for other, text in paragraphs.items()
            if locate_quote(text, quote)
        ]
        return errors
    # These two types fix the paragraph, so evidence from another one cannot prove the answer.
    expected = label
    if draft.type == _T.MATCHING_HEADINGS:
        expected = question.prompt["item"].removeprefix("Paragraph ").strip()
    elif draft.type == _T.MATCHING_INFORMATION:
        expected = _option_key(draft, key) or label
    if label != expected:
        return [f"[evidence_paragraph] quote paragraph {expected}, not paragraph {label}"]
    return []


def _text_errors(
    draft: DraftGroup, question: DraftQuestion, key: QuestionKey, paragraphs: Mapping[str, str]
) -> list[str]:
    answer = key.correct_answer.strip()
    if _exceeds_limit(answer, draft.word_limit, question.id):
        return [f"[answer_in_passage] {answer!r} breaks the word limit"]
    if not _in_passage(answer, paragraphs):
        return [f"[answer_in_passage] {answer!r} does not occur in the passage"]
    return []


def _in_passage(answer: str, paragraphs: Mapping[str, str]) -> bool:
    wanted = normalize(answer)
    return bool(wanted) and any(wanted in normalize(typable(t)) for t in paragraphs.values())


def _label(key: QuestionKey) -> str:
    return key.paragraph.strip().removeprefix("Paragraph ").strip()


def _option_key(draft: DraftGroup, key: QuestionKey) -> str | None:
    """The answer as the group spells it: "Not given" is ``NOT_GIVEN`` and "IV" is ``iv``."""
    wanted = "_".join(key.correct_answer.casefold().split())
    return next((o.key for o in draft.options or [] if o.key.casefold() == wanted), None)


# --------------------------------------------------------------------------- building


def _to_group(
    draft: DraftGroup,
    keys: Mapping[int, QuestionKey],
    errors: Mapping[int, list[str]],
    paragraphs: Mapping[str, str],
    version: int,
) -> KeyedGroup:
    keyed: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for number, question in enumerate(draft.questions, start=1):
        key, problems = keys.get(number), errors.get(number, [])
        notes: list[str] = []
        answer: str | list[str]
        accepted: list[str] = []
        if is_text_answer(draft.type):
            answer = key.correct_answer.strip() if key else ""
            accepted = _accepted_answers(draft, question, answer, key, paragraphs, notes)
        else:
            option = _option_key(draft, key) if key else None
            clash = any(problem.startswith("[distinct_answers]") for problem in problems)
            # No invented key: an empty list is valid (§6) and no response can match it.
            answer = [] if option is None or clash else option
        role: Role = "supports"
        if draft.type in NOT_GIVEN_OPTION_KEYS:
            role = _ROLES.get(answer, "anchor") if isinstance(answer, str) else "anchor"
        fields = {
            "correct_answer": answer,
            "accepted_answers": accepted,
            "evidence": _evidence(key, paragraphs, role),
            "distractor_note": ((key.distractor_note if key else None) or "").strip() or None,
            "difficulty": key.difficulty if key else 3,
            "status": "draft",  # the validator (R-22) promotes it
        }
        entry: dict[str, Any] = {}
        if problems:
            missing = any(problem.startswith(_QUOTE_RULE) for problem in problems)
            entry["error"] = EVIDENCE_NOT_FOUND if missing else INVALID_KEY
            entry["message"] = "; ".join(problems)
        if notes:
            entry["notes"] = notes
        keyed.append((fields, entry))
    if draft.type == _T.MCQ_MULTI:
        # The slots share one stem, so they can follow the passage (§R8 [group_order]).
        keyed.sort(key=lambda k: (k[0]["evidence"].paragraph, k[0]["evidence"].start_char))
    data = draft.model_dump()
    data["questions"] = [
        {**question, **fields}
        for question, (fields, _) in zip(data["questions"], keyed, strict=True)
    ]
    data["validation"] = {
        question.id: entry
        for question, (_, entry) in zip(draft.questions, keyed, strict=True)
        if entry
    }
    data["prompt_versions"] = {**draft.prompt_versions, "keys_evidence": version}
    return KeyedGroup.model_validate(data)


def _evidence(key: QuestionKey | None, paragraphs: Mapping[str, str], role: Role) -> TextEvidence:
    label, quote = (_label(key), key.quote.strip()) if key else ("", "")
    if label not in paragraphs:
        label = next(iter(paragraphs))
    text = paragraphs[label]
    # A quote that is not found keeps its words, so that the validator rejects it, and gets the
    # whole paragraph: never a guessed span.
    start, end = locate_quote(text, quote) or (0, max(len(text), 1))
    return TextEvidence(paragraph=label, start_char=start, end_char=end, quote=quote, role=role)


def _accepted_answers(
    draft: DraftGroup,
    question: DraftQuestion,
    answer: str,
    key: QuestionKey | None,
    paragraphs: Mapping[str, str],
    notes: list[str],
) -> list[str]:
    """The answer first, then every other form that the marker may accept."""
    accepted = [answer]
    for variant in (raw.strip() for raw in (key.accepted_answers if key else [])):
        if normalize(variant) in {normalize(form) for form in accepted}:
            continue
        if _exceeds_limit(variant, draft.word_limit, question.id):
            notes.append(f"Dropped {variant!r}: it breaks the word limit.")
        elif not _in_passage(variant, paragraphs):
            notes.append(f"Dropped {variant!r}: it does not occur in the passage.")
        elif is_fragment(variant, answer):
            notes.append(f"Dropped {variant!r}: it is only part of the answer {answer!r}.")
        else:
            accepted.append(variant)
    return accepted


# --------------------------------------------------------------------------- extraction


def _payload(draft: DraftGroup, numbers: Sequence[int]) -> str:
    """The group as the LLM sees it: numbered questions, without ids."""
    position = {str(q.id): number for number, q in enumerate(draft.questions, start=1)}
    template = draft.template and TEMPLATE_PLACEHOLDER.sub(
        lambda match: f"[Q{position.get(match.group(1).strip(), '?')}]", draft.template
    )
    payload = {
        "type": draft.type.value,
        "instructions": draft.instructions,
        "word_limit": draft.word_limit.model_dump() if draft.word_limit else None,
        "options": [option.model_dump() for option in draft.options or []],
        "allow_reuse": draft.allow_reuse,
        "template": template,
        "questions": [{"number": n, "prompt": draft.questions[n - 1].prompt} for n in numbers],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _feedback(errors: Mapping[int, list[str]], keys: Mapping[int, QuestionKey], detail: str) -> str:
    lines = [f"- Question {number}: {'; '.join(found)}" for number, found in errors.items()]
    kept = [f"question {n}: {k.correct_answer!r}" for n, k in keys.items() if n not in errors]
    if kept:
        lines.append(f"Answers that are already settled: {', '.join(kept)}.")
    if detail:
        lines.append(f"Your last reply did not match the schema:\n{detail}")
    return "\n".join(lines)


def _key_group(
    llm: StructuredLLM,
    draft: DraftGroup,
    *,
    state: ReadingGenerationState,
    passage: PassageDraft,
    model: str,
) -> KeyedGroup:
    paragraphs = {p.label: p.text for text in passage.texts for p in text.paragraphs}
    body, version = _strip_front_matter(PROMPT.read_text(encoding="utf-8"), PROMPT.name)
    system, user = body.split("<!-- user-prompt -->")
    title = passage.title if isinstance(passage, Passage) else state.topic
    texts = [text.model_dump() for text in passage.texts]
    source = json.dumps({"title": title, "texts": texts}, ensure_ascii=False)

    def ask(numbers: Sequence[int], feedback: str) -> tuple[dict[int, QuestionKey], str]:
        """The usable entries for these questions, and why the reply was refused, if it was."""
        message = Template(user).substitute(
            exam_type=state.exam_type,
            group=_payload(draft, numbers),
            feedback=feedback,
            passage=source,
        )
        try:
            reply = llm.generate_structured(
                GroupKeys,
                system.strip(),
                message.strip(),
                model=model,
                temperature=TEMPERATURE,
                max_tokens=MAX_TOKENS,
            )
        except LLMOutputError as exc:
            return {}, exc.errors
        except ValidationError as exc:  # FakeLLMClient has no repair step
            return {}, describe_validation_error(exc)
        counts = Counter(key.number for key in reply.questions)
        return {
            k.number: k for k in reply.questions if k.number in numbers and counts[k.number] == 1
        }, ""

    keys, detail = ask(range(1, len(draft.questions) + 1), "None.")
    errors = _errors(draft, keys, paragraphs)
    if errors:
        again, _ = ask(list(errors), _feedback(errors, keys, detail))
        keys |= again
        errors = _errors(draft, keys, paragraphs)
    for number, found in errors.items():
        logger.warning("%s question %d flagged: %s", draft.type, number, "; ".join(found))
    return _to_group(draft, keys, errors, paragraphs, version)


def extract_keys_evidence(
    state: ReadingGenerationState, *, llm: StructuredLLM
) -> ReadingGenerationState:
    """Turn every draft group in ``state.groups`` into a ``KeyedGroup``."""
    if not state.groups and isinstance(llm, FakeLLMClient):
        return state  # fake runs without a plan (R-14, R-17)
    if state.passage is None or not state.groups:
        raise ValueError("extract_keys_evidence requires a passage and question groups")
    model = load_llm_settings().model_generator
    groups: list[DraftGroup | QuestionGroup] = [
        _key_group(llm, group, state=state, passage=state.passage, model=model)
        if isinstance(group, DraftGroup)
        else group
        for group in state.groups
    ]
    return state.model_copy(update={"groups": groups})
