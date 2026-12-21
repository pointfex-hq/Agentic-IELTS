"""Answer keys, accepted answers and evidence: pipeline node 8 (MASTER_CONTEXT §9, L-15).

For each draft group from question generation (L-14) the LLM returns the final key,
accepted answer variants, an exact evidence quote, a difficulty and a distractor note.
Code then:

- times the evidence with ``find_quote`` (L-11). A quote that is not found is re-asked once
  with the transcript window around its closest match; if it is still not found, the
  question stays ``draft`` with ``validation.error = "evidence_not_found"``;
- keeps only accepted answers that fit the word limit, are not just part of the key, and
  are not already accepted by the grader (R-GEN-10, R-GRD-21, R-GRD-22). Every dropped
  variant is noted in the question's validation entry.
"""

import calendar
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from string import Template
from typing import Any, Protocol, Self
from uuid import UUID

from models import TypableText
from pydantic import BaseModel, ConfigDict, Field

from listening_core.grading.normalize import normalize
from listening_core.grading.numbers import int_to_words, words_to_int
from listening_core.grading.text_match import match_text
from listening_core.llm.client import StructuredLLM
from listening_core.schemas.grading import ReasonCode
from listening_core.schemas.question_bank import (
    LABELLING_TYPES,
    TEMPLATE_PLACEHOLDER,
    Evidence,
    Option,
    QuestionGroup,
    QuestionType,
    WordLimit,
    is_text_answer,
)
from listening_core.schemas.transcript import Transcript
from listening_core.transcripts import (
    DEFAULT_QUOTE_THRESHOLD,
    DEFAULT_WINDOW_PAD_S,
    find_quote,
    full_text,
    get_window,
)

_PROMPT_FILE = Path(__file__).resolve().parents[1] / "prompts" / "keys_evidence.v2.md"
TEMPERATURE = 0.4  # §10: questions
_MAX_TOKENS = 4000
EVIDENCE_NOT_FOUND = "evidence_not_found"
_ARTICLES = frozenset({"a", "an", "the"})
_FRONT_MATTER = re.compile(r"\A---\s*\n(?P<header>.*?)\n---\s*\n(?P<body>.*)\Z", re.DOTALL)
_HEADER_FIELD = re.compile(r"(?m)^(name|version):\s*(\S+)\s*$")
_USER_MARKER = "<!-- user-prompt -->"
_TIMESTAMP = re.compile(r"\[\d+:\d{2}\]")


class KeyExtractionError(RuntimeError):
    """The LLM did not return exactly one key per question."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# Input: ``DraftGroup`` from generate_questions.py (L-14). Pipeline nodes cannot import each
# other (mypy sees apps/pipeline/nodes as top-level modules), so the shape is mirrored here
# and every draft is validated into it.
class DraftQuestionIn(_Strict):
    id: UUID
    number: int
    type: QuestionType
    prompt: dict[str, str]
    correct_answer: str


class DraftGroupIn(_Strict):
    id: UUID
    type: QuestionType
    instructions: str
    word_limit: WordLimit | None
    options: list[Option] | None
    n_correct: int | None
    allow_reuse: bool
    image_key: str | None
    template: str | None
    questions: list[DraftQuestionIn]
    prompt_versions: dict[str, int]


class QuestionKey(_Strict):
    """What the LLM returns for one question."""

    number: int
    correct_answer: TypableText
    accepted_answers: list[TypableText] = []
    quote: TypableText
    difficulty: int = Field(ge=1, le=5)
    distractor_note: str | None = None


class GroupKeys(_Strict):
    """The structured output requested from the LLM: one entry per question."""

    questions: list[QuestionKey]


class KeyedGroup(_Strict):
    """A complete §6 group plus what the pipeline stores next to its questions."""

    group: QuestionGroup
    # questions.validation (§5), only for questions that need attention:
    # {"error": "evidence_not_found", "message": ...} and/or {"notes": [...]}.
    validation: dict[UUID, dict[str, Any]]
    prompt_versions: dict[str, int]  # questions.prompt_versions (§5)


# ---------------------------------------------------------------- prompt


@dataclass(frozen=True)
class KeysPrompt:
    system: str
    user: str
    name: str
    version: int


def render_keys_prompt(
    draft: DraftGroupIn,
    transcript: Transcript,
    *,
    questions: Sequence[DraftQuestionIn] | None = None,
    feedback: str = "",
) -> KeysPrompt:
    """Render the prompt for some or all questions of a group."""
    name, version, system, user_template = _load_prompt()
    payload = _group_payload(draft, draft.questions if questions is None else questions)
    user = Template(user_template).substitute(
        group=json.dumps(payload, ensure_ascii=False, indent=2),
        feedback=feedback.strip() or "None.",
        transcript=full_text(transcript),
    )
    return KeysPrompt(system.strip(), user.strip(), name, version)


def _group_payload(draft: DraftGroupIn, questions: Sequence[DraftQuestionIn]) -> dict[str, Any]:
    numbers = {str(question.id): question.number for question in draft.questions}
    template = draft.template
    if template:
        template = TEMPLATE_PLACEHOLDER.sub(
            lambda m: f"[Q{numbers.get(m.group(1).strip(), '?')}]", template
        )
    return {
        "type": draft.type.value,
        "instructions": draft.instructions,
        "word_limit": draft.word_limit.model_dump() if draft.word_limit else None,
        "options": [option.model_dump() for option in draft.options or []],
        "template": template,
        "questions": [
            {"number": q.number, "prompt": q.prompt, "proposed_answer": q.correct_answer}
            for q in questions
        ],
    }


@cache
def _load_prompt() -> tuple[str, int, str, str]:
    content = _PROMPT_FILE.read_text(encoding="utf-8")
    match = _FRONT_MATTER.match(content)
    if match is None:
        raise ValueError(f"{_PROMPT_FILE.name} must start with YAML front matter")
    header = dict(_HEADER_FIELD.findall(match.group("header")))
    if "name" not in header or not header.get("version", "").isdecimal():
        raise ValueError(f"{_PROMPT_FILE.name} front matter needs a name and a numeric version")
    body = match.group("body")
    if body.count(_USER_MARKER) != 1:
        raise ValueError(f"{_PROMPT_FILE.name} must contain exactly one user-prompt marker")
    system, user = body.split(_USER_MARKER)
    return header["name"], int(header["version"]), system, user


# ---------------------------------------------------------------- extraction


def extract_group_keys(
    llm: StructuredLLM, draft: DraftGroupIn, transcript: Transcript, *, model: str
) -> KeyedGroup:
    """Add keys, accepted answers, evidence, difficulty and distractor notes to one group."""
    prompt = render_keys_prompt(draft, transcript)
    keys = _ask(llm, prompt, draft.questions, transcript, model=model)
    notes: dict[UUID, list[str]] = {question.id: [] for question in draft.questions}
    answers = _final_answers(draft, keys, notes)

    evidence: dict[UUID, Evidence] = {}
    missing = []
    for question in draft.questions:
        located = _locate(transcript, keys[question.number].quote)
        if located is None:
            missing.append(question)
        else:
            evidence[question.id] = located
    errors: dict[UUID, str] = {}
    if missing:
        retry = _reask_quotes(llm, draft, missing, keys, transcript, model=model)
        for question in missing:
            quote = retry[question.number].quote.strip() or keys[question.number].quote
            located = _locate(transcript, quote)
            if located is None:
                errors[question.id] = (
                    f"The quote is not in the transcript, even after one re-ask: {quote!r}."
                )
                located = _whole_audio(transcript, quote)
            evidence[question.id] = located

    data = draft.model_dump(exclude={"prompt_versions"})
    for item, question in zip(data["questions"], draft.questions, strict=True):
        key = keys[question.number]
        item["correct_answer"] = answers[question.id]
        item["accepted_answers"] = (
            _accepted_answers(draft, question, answers[question.id], key, notes[question.id])
            if is_text_answer(draft.type)
            else []
        )
        item["evidence"] = evidence[question.id].model_dump()
        item["difficulty"] = key.difficulty
        item["distractor_note"] = (key.distractor_note or "").strip() or None
        item["status"] = "draft"  # validate_solver (L-16) promotes it
    return KeyedGroup(
        group=QuestionGroup.model_validate(data),
        validation=_validation(draft.questions, notes, errors),
        prompt_versions={**draft.prompt_versions, prompt.name: prompt.version},
    )


def _ask(
    llm: StructuredLLM,
    prompt: KeysPrompt,
    questions: Sequence[DraftQuestionIn],
    transcript: Transcript,
    *,
    model: str,
) -> dict[int, QuestionKey]:
    """Ask for one key per question; quotes are cleaned against the full transcript."""
    answer = llm.generate_structured(
        GroupKeys,
        prompt.system,
        prompt.user,
        model=model,
        temperature=TEMPERATURE,
        max_tokens=_MAX_TOKENS,
    )
    got = sorted(key.number for key in answer.questions)
    expected = sorted(question.number for question in questions)
    if got != expected:
        raise KeyExtractionError(f"Expected keys for questions {expected}, got {got}.")
    return {
        key.number: key.model_copy(update={"quote": clean_quote(key.quote, transcript)})
        for key in answer.questions
    }


def clean_quote(quote: str, transcript: Transcript) -> str:
    """Remove the ``[mm:ss]`` markers and ``Speaker:`` labels that ``full_text`` shows the
    LLM, in case it copied them into a quote; they are not spoken words."""
    text = _TIMESTAMP.sub(" ", quote)
    speakers = sorted({s.speaker for s in transcript.segments if s.speaker}, key=len, reverse=True)
    if speakers:
        names = "|".join(re.escape(speaker) for speaker in speakers)
        text = re.sub(rf"(?:^|(?<=\s))(?:{names}):\s*", " ", text)
    return " ".join(text.split())


def _reask_quotes(
    llm: StructuredLLM,
    draft: DraftGroupIn,
    missing: Sequence[DraftQuestionIn],
    keys: Mapping[int, QuestionKey],
    transcript: Transcript,
    *,
    model: str,
) -> dict[int, QuestionKey]:
    """Ask once more, only for the missing quotes, showing the transcript window."""
    quotes = [keys[question.number].quote for question in missing]
    listed = "\n".join(
        f"- Question {q.number}: {quote!r}" for q, quote in zip(missing, quotes, strict=True)
    )
    feedback = (
        "These quotes are not in the transcript. Copy each quote word for word from the "
        f"transcript excerpt below:\n{listed}"
    )
    prompt = render_keys_prompt(
        draft, quote_window(transcript, quotes), questions=missing, feedback=feedback
    )
    return _ask(llm, prompt, missing, transcript, model=model)


def quote_window(
    transcript: Transcript, quotes: Sequence[str], pad_s: float = DEFAULT_WINDOW_PAD_S
) -> Transcript:
    """The segments within ``pad_s`` of each quote's closest match (all, if none matches)."""
    chosen: set[int] = set()
    for quote in quotes:
        closest = find_quote(transcript, quote, threshold=0)
        if closest is None:
            return transcript
        chosen |= {id(segment) for segment in get_window(transcript, closest[0], closest[1], pad_s)}
    segments = [segment for segment in transcript.segments if id(segment) in chosen]
    return transcript.model_copy(update={"segments": segments})


def _locate(transcript: Transcript, quote: str) -> Evidence | None:
    # Same as verify_evidence.locate_evidence: pipeline nodes cannot import each other.
    match = find_quote(transcript, quote, DEFAULT_QUOTE_THRESHOLD)
    if match is None or not match[0] < match[1]:
        return None
    return Evidence(start_s=match[0], end_s=match[1], quote=quote.strip())


def _whole_audio(transcript: Transcript, quote: str) -> Evidence:
    # Same as verify_evidence.whole_audio_evidence: never a guessed span.
    start_s = min(segment.start_s for segment in transcript.segments)
    end_s = max(segment.end_s for segment in transcript.segments)
    return Evidence(start_s=start_s, end_s=end_s, quote=quote.strip())


# ---------------------------------------------------------------- keys and variants


def _final_answers(
    draft: DraftGroupIn, keys: Mapping[int, QuestionKey], notes: Mapping[UUID, list[str]]
) -> dict[UUID, str]:
    """Take the LLM's final key when it is valid; otherwise keep the proposed key."""
    option_keys = {option.key for option in draft.options or []}
    answers: dict[UUID, str] = {}
    for question in draft.questions:
        answer = keys[question.number].correct_answer.strip()
        if is_text_answer(draft.type):
            valid = bool(answer) and not _exceeds_limit(answer, draft.word_limit, question.id)
        else:
            answer = answer.upper()
            valid = answer in option_keys
        if not valid:
            notes[question.id].append(
                f"Kept the proposed key {question.correct_answer!r}: {answer!r} is not a valid key."
            )
            answer = question.correct_answer
        elif answer != question.correct_answer:
            notes[question.id].append(
                f"Key changed from {question.correct_answer!r} to {answer!r}."
            )
        answers[question.id] = answer
    if _needs_distinct_keys(draft) and len(set(answers.values())) != len(answers):
        for question in draft.questions:
            if answers[question.id] != question.correct_answer:
                notes[question.id].append(
                    "Kept the proposed key: each question in this group needs a different letter."
                )
            answers[question.id] = question.correct_answer
    return answers


def _needs_distinct_keys(draft: DraftGroupIn) -> bool:
    return (
        draft.type in LABELLING_TYPES
        or draft.type == QuestionType.MCQ_MULTI
        or (draft.type == QuestionType.MATCHING and not draft.allow_reuse)
    )


def _accepted_answers(
    draft: DraftGroupIn,
    question: DraftQuestionIn,
    answer: str,
    key: QuestionKey,
    notes: list[str],
) -> list[str]:
    """``answer`` first, then each variant that the grader does not already accept."""
    accepted = [answer]
    for raw in key.accepted_answers:
        variant = raw.strip()
        if not variant:
            continue
        if _exceeds_limit(variant, draft.word_limit, question.id):
            notes.append(f"Dropped {variant!r}: it breaks the word limit (R-GEN-09).")
        elif is_fragment(variant, answer):
            notes.append(f"Dropped {variant!r}: it is only part of the key {answer!r}.")
        elif _already_accepted(variant, accepted, draft.word_limit, question.id):
            notes.append(
                f"Dropped {variant!r}: the grader already accepts it (R-GRD-10, R-GRD-21, "
                "R-GRD-22)."
            )
        else:
            accepted.append(variant)
    for variant in [form for text in accepted for form in number_variants(text)]:
        if not _exceeds_limit(variant, draft.word_limit, question.id) and not _already_accepted(
            variant, accepted, draft.word_limit, question.id
        ):
            accepted.append(variant)
    return accepted


_MONTHS = frozenset(name.casefold() for name in calendar.month_name if name)


def number_variants(text: str) -> list[str]:
    """``text`` with its whole numbers from 0 to 100 in digits, and in words.

    The marker converts a number only when it is the whole answer (R-GRD-21), so "8 pm" must
    be listed next to "eight pm". Dates have other forms, which the key writer lists.
    """
    tokens = text.split()
    if _MONTHS & {token.casefold().strip(",") for token in tokens}:
        return []
    digits: list[str] = []
    words: list[str] = []
    while tokens:
        size = 2 if len(tokens) > 1 and words_to_int(" ".join(tokens[:2])) is not None else 1
        token, tokens = " ".join(tokens[:size]), tokens[size:]
        value = words_to_int(token)
        if value is None and token.isdecimal() and str(int(token)) == token and int(token) <= 100:
            value = int(token)
        digits.append(token if value is None else str(value))
        words.append(token if value is None else int_to_words(value))
    return [form for form in (" ".join(digits), " ".join(words)) if form != text]


def is_fragment(variant: str, answer: str) -> bool:
    """True if ``variant`` is only articles, or a shorter run of the key's words
    (``"week"`` for ``"week nine"``), so accepting it would mark wrong answers correct."""
    variant_words = _content_words(variant)
    answer_words = _content_words(answer)
    if not variant_words:
        return True
    size = len(variant_words)
    return size < len(answer_words) and any(
        answer_words[i : i + size] == variant_words for i in range(len(answer_words) - size + 1)
    )


def _content_words(text: str) -> list[str]:
    words = normalize(text).split()
    while words and words[0] in _ARTICLES:
        words.pop(0)
    return words


def _exceeds_limit(text: str, word_limit: WordLimit | None, question_id: UUID) -> bool:
    result = match_text(text, [text], word_limit, question_id=question_id)
    return result.reason_code == ReasonCode.EXCEEDS_WORD_LIMIT


def _already_accepted(
    variant: str, accepted: Sequence[str], word_limit: WordLimit | None, question_id: UUID
) -> bool:
    result = match_text(variant, accepted, word_limit, question_id=question_id)
    return result.reason_code == ReasonCode.CORRECT


def _validation(
    questions: Sequence[DraftQuestionIn],
    notes: Mapping[UUID, list[str]],
    errors: Mapping[UUID, str],
) -> dict[UUID, dict[str, Any]]:
    validation: dict[UUID, dict[str, Any]] = {}
    for question in questions:
        entry: dict[str, Any] = {}
        if question.id in errors:
            entry["error"] = EVIDENCE_NOT_FOUND
            entry["message"] = errors[question.id]
        if notes[question.id]:
            entry["notes"] = list(notes[question.id])
        if entry:
            validation[question.id] = entry
    return validation


# ---------------------------------------------------------------- pipeline node


class KeysState(Protocol):
    """The ``GenerationState`` fields (§9) this node reads and writes.

    ``groups`` holds L-14's ``DraftGroup`` objects on the way in and ``KeyedGroup`` objects
    on the way out.
    """

    @property
    def transcript(self) -> Transcript | None: ...

    @property
    def groups(self) -> Sequence[BaseModel]: ...

    def model_copy(
        self, *, update: Mapping[str, Any] | None = None, deep: bool = False
    ) -> Self: ...


def extract_keys_evidence[StateT: KeysState](
    state: StateT, *, llm: StructuredLLM, model: str
) -> StateT:
    """Key every draft group in ``state.groups``. Bind ``llm`` and ``model`` with
    ``functools.partial`` in the graph."""
    if state.transcript is None or not state.transcript.segments:
        raise ValueError("extract_keys_evidence needs state.transcript with segments")
    transcript = state.transcript
    drafts = [DraftGroupIn.model_validate(group.model_dump()) for group in state.groups]
    keyed = [extract_group_keys(llm, draft, transcript, model=model) for draft in drafts]
    return state.model_copy(update={"groups": keyed})
