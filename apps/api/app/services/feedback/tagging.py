"""Error taxonomy tagging: deterministic rules first, LLM fallback (MASTER_CONTEXT §6, §11; L-30).

    tags = tag_answers(attempt_id)

* Rule-based mapping from ``reason_code`` (§11):
  ``spelling_near_miss`` -> ``spelling``, ``plural_mismatch`` -> ``plural``,
  ``exceeds_word_limit`` -> ``word_limit``, ``blank`` -> ``blank``.
* ``number_confusion`` detection: when both learner and correct/accepted answers are numbers
  forming a teen/ty confusion pair (13/30, 14/40, ..., 19/90, digits or English words).
* Remaining wrong answers: structured LLM classification into ``distractor_trap``,
  ``paraphrase_miss``, ``missed_signpost``, or ``other`` at temperature 0 with confidence in
  ``[0, 1]``; confidence below 0.5 falls back to ``other``.
* Reading answers (MASTER_CONTEXT_READING §R10, R-26): the same reason-code rules, then
  ``tfng_confusion`` by rule instead of ``number_confusion``, then the LLM with its own prompt and
  the tags ``distractor_trap``, ``paraphrase_miss``, ``main_idea_miss`` or ``other``.
* Persists ``answers.error_tags`` idempotently (never overwrites non-empty tags, never holds a
  database transaction open during LLM calls) and invokes ``update_progress`` in the write
  transaction once all incorrect answers have tags.
"""

import json
import logging
import os
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from string import Template
from typing import Any, Literal
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field

from app.deps import Cursor
from app.services.feedback.explainer import (
    is_tfng_confusion,
    passage_text,
    passage_window,
    question_text,
)
from app.services.progress import update_progress
from listening_core.config import load_llm_settings
from listening_core.grading.normalize import normalize
from listening_core.grading.numbers import words_to_int
from listening_core.llm.client import StructuredLLM, create_llm_client
from listening_core.schemas.feedback import ErrorTag
from listening_core.schemas.grading import ReasonCode
from listening_core.schemas.question_bank import (
    Evidence,
    Option,
    QuestionType,
    TextEvidence,
    is_text_answer,
)
from listening_core.schemas.reading import Paragraph
from listening_core.schemas.transcript import Transcript
from listening_core.transcripts import DEFAULT_WINDOW_PAD_S, full_text, get_window

logger = logging.getLogger("app.feedback.tagging")

Transaction = Callable[[], AbstractContextManager[Cursor]]

TEMPERATURE = 0.0  # L-30: deterministic classification
MAX_TOKENS = 250
CONFIDENCE_THRESHOLD = 0.5  # L-30: confidence below 0.5 -> other

RULE_TAGS: Mapping[ReasonCode, ErrorTag] = {
    ReasonCode.SPELLING_NEAR_MISS: ErrorTag.SPELLING,
    ReasonCode.PLURAL_MISMATCH: ErrorTag.PLURAL,
    ReasonCode.EXCEEDS_WORD_LIMIT: ErrorTag.WORD_LIMIT,
    ReasonCode.BLANK: ErrorTag.BLANK,
}

LLMTag = Literal["distractor_trap", "paraphrase_miss", "missed_signpost", "other"]
LLM_TAGS: frozenset[ErrorTag] = frozenset(
    {
        ErrorTag.DISTRACTOR_TRAP,
        ErrorTag.PARAPHRASE_MISS,
        ErrorTag.MISSED_SIGNPOST,
        ErrorTag.OTHER,
    }
)

# Classic IELTS Listening teen/ty acoustic confusion pairs (13/30 .. 19/90).
TEEN_TY_PAIRS: Mapping[int, int] = {
    13: 30,
    30: 13,
    14: 40,
    40: 14,
    15: 50,
    50: 15,
    16: 60,
    60: 16,
    17: 70,
    70: 17,
    18: 80,
    80: 18,
    19: 90,
    90: 19,
}

_DIGITS = re.compile(r"^\d+$")

_PROMPT_FILE = Path(__file__).with_name("prompts") / "tag.v1.md"
_READING_PROMPT_FILE = _PROMPT_FILE.with_name("reading_tag.v1.md")
_FRONT_MATTER = re.compile(r"\A---\s*\n(?P<header>.*?)\n---\s*\n(?P<body>.*)\Z", re.DOTALL)
_HEADER_FIELD = re.compile(r"(?m)^(name|version|inputs):\s*(.+?)\s*$")
_USER_MARKER = "<!-- user-prompt -->"

_WRONG_ANSWERS_FOR_TAGGING = """SELECT a.id AS answer_id,a.question_id,a.response,a.reason_code,
a.error_tags,q.prompt,q.correct_answer,q.accepted_answers,q.evidence,q.distractor_note,
g.type,g.instructions,g.options,s.audio_id,e.module,p.texts AS passage_texts,
(SELECT jsonb_agg(o.correct_answer ORDER BY o.number) FROM questions o WHERE o.group_id=g.id)
AS group_keys
FROM attempts t JOIN answers a ON a.attempt_id=t.id JOIN questions q ON q.id=a.question_id
JOIN question_groups g ON g.id=q.group_id JOIN sections s ON s.id=g.section_id
JOIN tests e ON e.id=t.test_id LEFT JOIN passages p ON p.id=s.passage_id
WHERE t.id=%(attempt)s AND t.status='submitted' AND a.is_correct IS FALSE
ORDER BY q.number"""


class _UnsetType:
    """Sentinel distinguishing omitted ``llm`` from an explicit ``llm=None``."""


_UNSET = _UnsetType()


class TagClassification(BaseModel):
    """Structured LLM output for wrong answers not resolved by deterministic rules."""

    model_config = ConfigDict(extra="forbid")

    error_tag: LLMTag
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str = ""


class ReadingTagClassification(BaseModel):
    """``TagClassification`` with the tags the LLM may choose for Reading (§R10)."""

    model_config = ConfigDict(extra="forbid")

    error_tag: Literal["distractor_trap", "paraphrase_miss", "main_idea_miss", "other"]
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str = ""


TagSource = Literal["rule", "llm", "fallback"]


@dataclass(frozen=True)
class TagResult:
    """Classification result for one wrong answer."""

    tag: ErrorTag
    source: TagSource
    confidence: float | None = None
    prompt_version: str | None = None


@dataclass(frozen=True)
class TagPromptFile:
    name: str
    version: int
    inputs: tuple[str, ...]
    system: Template
    user: Template

    @property
    def tag(self) -> str:
        return f"{self.name}.v{self.version}"


@dataclass(frozen=True)
class RenderedTagPrompt:
    system: str
    user: str


@dataclass(frozen=True)
class TagContext:
    """All inputs needed to tag one wrong or blank answer."""

    answer_id: UUID
    question_id: UUID
    question_type: QuestionType
    prompt: Mapping[str, Any]
    instructions: str
    options: tuple[Option, ...]
    response: str | None
    correct_answers: tuple[str, ...]
    accepted_answers: tuple[str, ...]
    evidence: Evidence | None
    distractor_note: str | None
    reason_code: ReasonCode
    transcript: Transcript | None = field(default=None, repr=False)
    is_reading: bool = False
    text_evidence: TextEvidence | None = None  # Reading, instead of ``evidence``
    paragraphs: tuple[Paragraph, ...] = field(default=(), repr=False)

    @property
    def is_text(self) -> bool:
        return is_text_answer(self.question_type)

    def window(self) -> Transcript | None:
        if self.transcript is None or self.evidence is None:
            return None
        segments = get_window(
            self.transcript, self.evidence.start_s, self.evidence.end_s, DEFAULT_WINDOW_PAD_S
        )
        return self.transcript.model_copy(update={"segments": segments}) if segments else None


# --------------------------------------------------------------------------- prompt


@cache
def load_prompt(path: Path = _PROMPT_FILE) -> TagPromptFile:
    content = path.read_text(encoding="utf-8")
    match = _FRONT_MATTER.match(content)
    if match is None:
        raise ValueError(f"{path.name} must start with front matter")
    header = dict(_HEADER_FIELD.findall(match.group("header")))
    if "name" not in header or not header.get("version", "").isdecimal():
        raise ValueError(f"{path.name} front matter needs a name and a numeric version")
    body = match.group("body")
    if body.count(_USER_MARKER) != 1:
        raise ValueError(f"{path.name} must contain exactly one user-prompt marker")
    system, user = body.split(_USER_MARKER)
    inputs = tuple(item.strip() for item in header.get("inputs", "").split(",") if item.strip())
    return TagPromptFile(
        header["name"],
        int(header["version"]),
        inputs,
        Template(system.strip()),
        Template(user.strip()),
    )


PROMPT_VERSION = load_prompt().tag
READING_PROMPT_VERSION = load_prompt(_READING_PROMPT_FILE).tag


def render_prompt(context: TagContext) -> RenderedTagPrompt:
    """Render system and user prompts; learner and transcript text stay in ``user`` only."""
    prompt = load_prompt()
    window = context.window()
    evidence_time = _time_range(context.evidence) if context.evidence else "(unknown)"
    evidence_quote = _quoted(context.evidence.quote) if context.evidence else "(none)"
    user = prompt.user.substitute(
        **_question_inputs(context),
        evidence_time=evidence_time,
        evidence_quote=evidence_quote,
        transcript_window=full_text(window) if window else "(unavailable)",
    )
    return RenderedTagPrompt(prompt.system.substitute(), user)


def render_reading_prompt(context: TagContext) -> RenderedTagPrompt:
    prompt = load_prompt(_READING_PROMPT_FILE)
    evidence = context.text_evidence
    user = prompt.user.substitute(
        **_question_inputs(context),
        evidence_paragraph=evidence.paragraph if evidence else "(unknown)",
        evidence_quote=_quoted(evidence.quote) if evidence else "(none)",
        passage_window=passage_text(context.paragraphs) or "(unavailable)",
    )
    return RenderedTagPrompt(prompt.system.substitute(), user)


def _question_inputs(context: TagContext) -> dict[str, str]:
    """The prompt inputs that do not depend on the module."""
    others = [a for a in context.accepted_answers if a not in context.correct_answers]
    if context.is_text:
        correct_display = " / ".join(_quoted(a) for a in context.correct_answers)
    else:
        option_texts = {o.key.upper(): o.text for o in context.options}
        correct_display = " and ".join(
            f"{k} ({option_texts[k.upper()]})" if option_texts.get(k.upper()) else k
            for k in context.correct_answers
        )
    answered = (context.response or "").strip()
    return {
        "question_type": context.question_type.value,
        "instructions": " ".join(context.instructions.split()),
        "question": _quoted(question_text(context.prompt)),
        "options": "\n".join(f"{o.key}: {o.text}" for o in context.options) or "(none)",
        "learner_answer": _quoted(context.response) if answered else "(blank)",
        "correct_answer": correct_display or "(none)",
        "accepted_answers": ", ".join(_quoted(a) for a in others) or "(none)",
        "distractor_note": context.distractor_note or "(none)",
    }


def _quoted(value: str | None) -> str:
    """JSON string literal so learner text cannot break out of its line or quotes."""
    return json.dumps(value or "", ensure_ascii=False)


def _mmss(seconds: float) -> str:
    minutes, rest = divmod(int(max(0.0, seconds)), 60)
    return f"{minutes:02d}:{rest:02d}"


def _time_range(evidence: Evidence) -> str:
    return f"{_mmss(evidence.start_s)}-{_mmss(evidence.end_s)}"


# --------------------------------------------------------------------------- deterministic rules


def parse_number(value: str | None) -> int | None:
    """Parse a standalone non-negative integer written as digits or English words (0..100)."""
    if not value:
        return None
    normalized = normalize(value)
    if not normalized:
        return None
    if _DIGITS.fullmatch(normalized):
        return int(normalized)
    return words_to_int(normalized)


def is_number_confusion(
    response: str | None,
    correct_answers: Sequence[str],
    accepted_answers: Sequence[str] = (),
) -> bool:
    """True when learner and correct/accepted answers are numbers in a 13/30..19/90 pair."""
    learner_num = parse_number(response)
    if learner_num is None:
        return False
    expected_counterpart = TEEN_TY_PAIRS.get(learner_num)
    if expected_counterpart is None:
        return False
    for candidate in (*correct_answers, *accepted_answers):
        if parse_number(candidate) == expected_counterpart:
            return True
    return False


def rule_based_tag(context: TagContext) -> ErrorTag | None:
    """Return a deterministic ``ErrorTag`` when rules decide the error, else ``None``."""
    if context.reason_code in RULE_TAGS:
        return RULE_TAGS[context.reason_code]
    if not (context.response or "").strip():
        return ErrorTag.BLANK
    if context.is_reading:  # teen/ty confusion is a listening mistake, so it is not checked
        confused = is_tfng_confusion(
            context.question_type, context.response, context.correct_answers
        )
        return ErrorTag.TFNG_CONFUSION if confused else None
    if context.is_text and is_number_confusion(
        context.response, context.correct_answers, context.accepted_answers
    ):
        return ErrorTag.NUMBER_CONFUSION
    return None


# --------------------------------------------------------------------------- classifier


def classify_tag(
    context: TagContext,
    llm: StructuredLLM | None,
    *,
    model: str,
) -> TagResult:
    """Classify one wrong answer: deterministic rules first, then LLM fallback at temp 0."""
    rule_tag = rule_based_tag(context)
    if rule_tag is not None:
        return TagResult(tag=rule_tag, source="rule", confidence=1.0)
    if llm is None or not model:
        return TagResult(tag=ErrorTag.OTHER, source="fallback")
    schema: type[TagClassification] | type[ReadingTagClassification]
    if context.is_reading:
        prompt, schema = render_reading_prompt(context), ReadingTagClassification
        version = READING_PROMPT_VERSION
    else:
        prompt, schema, version = render_prompt(context), TagClassification, PROMPT_VERSION
    try:
        result = llm.generate_structured(
            schema,
            prompt.system,
            prompt.user,
            model=model,
            temperature=TEMPERATURE,
            max_tokens=MAX_TOKENS,
            learner_path=True,
        )
    except Exception as exc:  # learner path: budget, transient, or output failure -> other
        logger.warning(
            "error tagging llm fallback failed answer=%s error=%s",
            context.answer_id,
            type(exc).__name__,
        )
        return TagResult(tag=ErrorTag.OTHER, source="fallback")
    if result.confidence < CONFIDENCE_THRESHOLD:
        return TagResult(
            tag=ErrorTag.OTHER,
            source="llm",
            confidence=result.confidence,
            prompt_version=version,
        )
    tag = ErrorTag(result.error_tag)
    if not context.is_reading and tag not in LLM_TAGS:
        tag = ErrorTag.OTHER
    return TagResult(
        tag=tag,
        source="llm",
        confidence=result.confidence,
        prompt_version=version,
    )


# --------------------------------------------------------------------------- persistence


@contextmanager
def database_transaction() -> Iterator[Cursor]:
    """One transaction on its own connection, committed when the block ends without error."""
    url = os.environ["DATABASE_URL"]
    with psycopg.connect(url, row_factory=dict_row) as connection, connection.cursor() as cursor:
        yield cursor


def build_tag_context(row: Mapping[str, Any], transcript: Transcript | None) -> TagContext:
    """Build a ``TagContext`` from one ``_WRONG_ANSWERS_FOR_TAGGING`` row."""
    question_type = QuestionType(row["type"])
    if is_text_answer(question_type):
        correct: tuple[str, ...] = (str(row["correct_answer"]),)
    elif question_type == QuestionType.MCQ_MULTI:
        keys = (key for value in row.get("group_keys") or () for key in _keys(value))
        correct = tuple(dict.fromkeys(keys))
    else:
        correct = _keys(row["correct_answer"])
    is_reading = row.get("module") == "reading"
    evidence: Evidence | None = None
    text_evidence: TextEvidence | None = None
    raw_evidence = row.get("evidence")
    if raw_evidence and is_reading:
        try:
            text_evidence = TextEvidence.model_validate(raw_evidence)
        except ValueError:
            text_evidence = None
    elif raw_evidence:
        try:
            evidence = Evidence.model_validate(raw_evidence)
        except ValueError:
            evidence = None
    return TagContext(
        answer_id=row["answer_id"],
        question_id=row["question_id"],
        question_type=question_type,
        prompt=row["prompt"] or {},
        instructions=row["instructions"] or "",
        options=tuple(Option.model_validate(option) for option in row["options"] or ()),
        response=_response_value(row["response"]),
        correct_answers=correct,
        accepted_answers=tuple(str(a) for a in row["accepted_answers"] or ()),
        evidence=evidence,
        distractor_note=row["distractor_note"],
        reason_code=_reason(row["reason_code"]),
        transcript=transcript,
        is_reading=is_reading,
        text_evidence=text_evidence,
        paragraphs=passage_window(row.get("passage_texts"), text_evidence.paragraph)
        if text_evidence
        else (),
    )


def tag_answers(
    attempt_id: UUID,
    *,
    llm: StructuredLLM | _UnsetType | None = _UNSET,
    model: str = "",
    transaction: Transaction = database_transaction,
) -> dict[UUID, list[ErrorTag]]:
    """Tag every wrong/blank answer of a submitted attempt and persist ``answers.error_tags``.

    Idempotent: answers that already have non-empty ``error_tags`` are preserved without
    re-calling the LLM. LLM calls run outside any database transaction. Once all wrong answers
    have tags, ``update_progress`` is invoked in the write transaction.
    """
    resolved_llm, resolved_model = _resolve_llm(llm, model)

    existing_tags: dict[UUID, list[ErrorTag]] = {}
    pending_rows: list[dict[str, Any]] = []
    transcripts: dict[UUID, Transcript] = {}

    with transaction() as db:
        db.execute("SELECT status FROM attempts WHERE id=%s", (attempt_id,))
        attempt_row = db.fetchone()
        if attempt_row is None or attempt_row["status"] != "submitted":
            return {}
        db.execute(_WRONG_ANSWERS_FOR_TAGGING, {"attempt": attempt_id})
        rows = db.fetchall()
        for row in rows:
            stored = _parse_stored_tags(row.get("error_tags"))
            if stored:
                existing_tags[row["answer_id"]] = stored
            else:
                pending_rows.append(row)
        if not pending_rows:
            update_progress(db, attempt_id)
            return existing_tags
        # Only load transcripts for rows that deterministic rules cannot resolve.
        need_transcript_audio_ids: set[UUID] = set()
        for row in pending_rows:
            if row["audio_id"] is None:  # Reading: the passage is already in the row
                continue
            try:
                if rule_based_tag(build_tag_context(row, None)) is None:
                    need_transcript_audio_ids.add(row["audio_id"])
            except Exception as exc:
                logger.warning(
                    "tagging row unreadable during pre-check answer=%s error=%s",
                    row.get("answer_id"),
                    type(exc).__name__,
                )
        if need_transcript_audio_ids:
            transcripts = _load_transcripts(db, need_transcript_audio_ids)

    computed: dict[UUID, list[ErrorTag]] = {}
    for row in pending_rows:
        try:
            context = build_tag_context(row, transcripts.get(row["audio_id"]))
            result = classify_tag(context, resolved_llm, model=resolved_model)
            computed[context.answer_id] = [result.tag]
        except Exception as exc:
            logger.warning(
                "tagging failed for unreadable row answer=%s error=%s",
                row.get("answer_id"),
                type(exc).__name__,
            )
            fallback_tag = RULE_TAGS.get(_reason(row.get("reason_code")), ErrorTag.OTHER)
            computed[row["answer_id"]] = [fallback_tag]

    with transaction() as db:
        for answer_id, tags in computed.items():
            db.execute(
                """UPDATE answers SET error_tags=%s, updated_at=now()
                WHERE id=%s AND coalesce(cardinality(error_tags), 0)=0""",
                ([tag.value for tag in tags], answer_id),
            )
        update_progress(db, attempt_id)

    return {**existing_tags, **computed}


def _resolve_llm(
    llm: StructuredLLM | _UnsetType | None, model: str
) -> tuple[StructuredLLM | None, str]:
    if not isinstance(llm, _UnsetType):
        return llm, model
    settings = load_llm_settings()
    resolved_model = model or settings.model_explainer
    if settings.provider and resolved_model:
        try:
            return create_llm_client(settings), resolved_model
        except Exception as exc:
            logger.warning("tagging LLM disabled: %s: %s", type(exc).__name__, exc)
    return None, resolved_model


def _parse_stored_tags(raw: Any) -> list[ErrorTag]:
    if not raw:
        return []
    tags: list[ErrorTag] = []
    for item in raw:
        try:
            tags.append(ErrorTag(str(item)))
        except ValueError:
            continue
    return tags


def _keys(value: Any) -> tuple[str, ...]:
    return tuple(str(key) for key in value) if isinstance(value, list) else (str(value),)


def _response_value(response: Any) -> str | None:
    if isinstance(response, dict):
        value = response.get("text", response.get("choice"))
        return value if isinstance(value, str) else None
    return None


def _reason(code: str | None) -> ReasonCode:
    if code is None or code not in ReasonCode or code == ReasonCode.CORRECT:
        return ReasonCode.WRONG
    return ReasonCode(code)


def _load_transcripts(db: Cursor, audio_ids: set[UUID]) -> dict[UUID, Transcript]:
    db.execute(
        "SELECT audio_id,source,segments FROM transcripts WHERE audio_id=ANY(%s)",
        (list(audio_ids),),
    )
    transcripts: dict[UUID, Transcript] = {}
    for row in db.fetchall():
        try:
            transcripts[row["audio_id"]] = Transcript.model_validate(row)
        except ValueError:
            logger.warning("transcript unreadable audio=%s; continuing without", row["audio_id"])
    return transcripts
