"""Next-practice recommendations (L-32, §11).

Code chooses the sets; the LLM never does. A practice set is one section of a published
test that the learner has not attempted yet (in any attempt, any mode). Among the question
types of those sets:

* ``weakest_type``: the type with the lowest accuracy among types with at least
  ``MIN_ANSWERED`` answers (``user_type_stats``, the progress dashboard's numbers);
* ``least_practiced``: when no such type exists, the type with the fewest answers.

Up to ``MAX_SETS`` sets of that type are returned, newest test first. Ties are broken by
the ``QuestionType`` order, so the same data always gives the same answer.

The tip is written by the LLM from structured stats only: the type, the accuracy (rounded
to 10 %) and the type's most common error tag. No learner text goes to the LLM. The reply is
cached by those inputs; if the LLM is off or fails, a fixed tip per error tag is used.
"""

import logging
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from functools import cache
from pathlib import Path
from string import Template
from typing import Annotated
from uuid import UUID

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, field_validator

from app.deps import Cursor
from app.schemas.http import Recommendation, RecommendationReason
from listening_core.config import load_llm_settings
from listening_core.llm.client import StructuredLLM, create_llm_client
from listening_core.schemas.feedback import ErrorTag
from listening_core.schemas.question_bank import QuestionType

logger = logging.getLogger(__name__)

MIN_ANSWERED = 10  # §11: accuracy counts from 10 answers of a type
MAX_SETS = 3
TIP_MAX_CHARS = 300
TEMPERATURE = 0.3  # §10: explainer temperature; the tip is learner feedback too
MAX_TOKENS = 200
CACHE_TTL = timedelta(days=30)  # the inputs are a few labels; the prompt version is in the key

_TYPE_ORDER = {question_type: index for index, question_type in enumerate(QuestionType)}
_TAG_ORDER = {tag: index for index, tag in enumerate(ErrorTag)}


# --------------------------------------------------------------------------- selection


@dataclass(frozen=True)
class TypeStats:
    attempted: int
    correct: int

    @property
    def accuracy(self) -> float:
        return self.correct / self.attempted if self.attempted else 0.0


@dataclass(frozen=True)
class PracticeSet:
    test_id: UUID
    section_no: int
    question_types: tuple[QuestionType, ...]  # in question order, each once


def choose_type(
    available: Iterable[QuestionType], stats: Mapping[QuestionType, TypeStats]
) -> tuple[QuestionType, RecommendationReason] | None:
    """The type to practise, among the types of the sets the learner can still take."""
    types = sorted(set(available), key=_TYPE_ORDER.__getitem__)
    if not types:
        return None
    none = TypeStats(0, 0)
    counted = [kind for kind in types if stats.get(kind, none).attempted >= MIN_ANSWERED]
    if counted:
        return min(counted, key=lambda kind: stats[kind].accuracy), "weakest_type"
    return min(types, key=lambda kind: stats.get(kind, none).attempted), "least_practiced"


def pick_sets(sets: Sequence[PracticeSet], question_type: QuestionType) -> list[PracticeSet]:
    """``sets`` come newest first; keep that order."""
    return [item for item in sets if question_type in item.question_types][:MAX_SETS]


def top_error_tag(counts: Mapping[str, int]) -> ErrorTag | None:
    tags = [(count, ErrorTag(tag)) for tag, count in counts.items() if tag in _TAG_ORDER]
    if not tags:
        return None
    return min(tags, key=lambda item: (-item[0], _TAG_ORDER[item[1]]))[1]


# --------------------------------------------------------------------------- tip


@dataclass(frozen=True)
class TipStats:
    """Everything the tip is written from: no learner text."""

    question_type: QuestionType
    accuracy_pct: int | None  # rounded to 10; None below MIN_ANSWERED answers
    error_tag: ErrorTag | None


def tip_stats(
    question_type: QuestionType, stats: TypeStats | None, error_tag: ErrorTag | None
) -> TipStats:
    accuracy = None
    if stats is not None and stats.attempted >= MIN_ANSWERED:
        accuracy = round(stats.accuracy * 10) * 10
    return TipStats(question_type, accuracy, error_tag)


class StudyTip(BaseModel):
    """The LLM reply. The checks run on every reply and on every cached reply."""

    model_config = ConfigDict(extra="forbid")

    tip: str

    @field_validator("tip")
    @classmethod
    def _two_short_sentences(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("the tip is empty")
        if len(value) > TIP_MAX_CHARS:
            raise ValueError(f"the tip is longer than {TIP_MAX_CHARS} characters")
        if len(_SENTENCE_BREAK.split(value)) > 2:
            raise ValueError("the tip has more than 2 sentences")
        return value


_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=[\"'A-Z])")

_TAG_MEANING: Mapping[ErrorTag, str] = {
    ErrorTag.SPELLING: "spelling (a word or name spelled wrongly)",
    ErrorTag.PLURAL: "plural (singular written for plural, or the other way round)",
    ErrorTag.WORD_LIMIT: "word limit (more words than the instructions allow)",
    ErrorTag.NUMBER_CONFUSION: "number confusion (for example 13 and 30)",
    ErrorTag.BLANK: "blank (no answer written)",
    ErrorTag.DISTRACTOR_TRAP: "distractor trap (a detail the speaker mentioned and then "
    "corrected or ruled out)",
    ErrorTag.PARAPHRASE_MISS: "paraphrase miss (the audio said the answer in other words)",
    ErrorTag.MISSED_SIGNPOST: "missed signpost (lost the place at words like next or however)",
    ErrorTag.TFNG_CONFUSION: "true, false and not given confusion (mixed up a statement the "
    "passage contradicts with one it does not mention)",
    ErrorTag.MAIN_IDEA_MISS: "main idea miss (chose a detail instead of the main idea)",
    ErrorTag.OTHER: "other",
}

# Used when the LLM is off or fails: two sentences per error tag, reviewed by hand.
STATIC_TIPS: Mapping[ErrorTag | None, str] = {
    ErrorTag.SPELLING: "Check every letter of names and words the speaker spells out. "
    "Practise writing common IELTS words, such as days, months and street names, correctly.",
    ErrorTag.PLURAL: "Listen for a final -s and check whether the gap needs a plural noun. "
    "Read the words around each gap before the audio starts.",
    ErrorTag.WORD_LIMIT: "Read the word limit in the instructions before each group of "
    "questions. Write only the words that fill the gap, because extra words make it wrong.",
    ErrorTag.NUMBER_CONFUSION: "Listen to the stress in numbers: thirteen is stressed at the "
    "end, thirty at the start. Write numbers as digits while you listen and check the context.",
    ErrorTag.BLANK: "Write an answer for every question, because a blank always scores 0 and "
    "a guess costs nothing. If you miss one, move on with the audio and guess at the end.",
    ErrorTag.DISTRACTOR_TRAP: "Speakers often give one answer and then correct it, so keep "
    "listening after the first option you hear. Wait for words like actually or sorry.",
    ErrorTag.PARAPHRASE_MISS: "The audio rarely uses the same words as the question, so listen "
    "for synonyms. Before the audio starts, think of other ways to say the key words.",
    ErrorTag.MISSED_SIGNPOST: "Signpost words such as next, however and finally show where the "
    "speaker is. Follow the question numbers and listen for them so you do not get lost.",
    ErrorTag.TFNG_CONFUSION: "Choose False or No only when the passage says the opposite of the "
    "statement. If the passage neither supports nor contradicts it, choose Not given.",
    ErrorTag.MAIN_IDEA_MISS: "Read the whole paragraph and say its main point in your own words "
    "before you look at the headings. Reject a heading that covers only one detail.",
    ErrorTag.OTHER: "Read the questions before the audio starts and predict the kind of answer "
    "each needs. Then compare your answers with the transcript on the feedback page.",
    None: "Read the questions before the audio starts and predict the kind of answer each "
    "needs. Then compare your answers with the transcript on the feedback page.",
}


@dataclass(frozen=True)
class TipPrompt:
    version: str
    system: str
    user: Template


_PROMPT_FILE = Path(__file__).parent / "feedback" / "prompts" / "tip.v1.md"
_FRONT_MATTER = re.compile(r"\A---\s*\n(?P<header>.*?)\n---\s*\n(?P<body>.*)\Z", re.DOTALL)
_USER_MARKER = "<!-- user-prompt -->"


@cache
def load_tip_prompt() -> TipPrompt:
    match = _FRONT_MATTER.match(_PROMPT_FILE.read_text(encoding="utf-8"))
    if match is None or match.group("body").count(_USER_MARKER) != 1:
        raise ValueError(f"{_PROMPT_FILE.name} needs front matter and one user-prompt marker")
    header = dict(re.findall(r"(?m)^(name|version):\s*(.+?)\s*$", match.group("header")))
    system, user = match.group("body").split(_USER_MARKER)
    return TipPrompt(f"{header['name']}.v{header['version']}", system.strip(), Template(user))


def render_tip_prompt(stats: TipStats) -> tuple[str, str]:
    prompt = load_tip_prompt()
    user = prompt.user.substitute(
        question_type=stats.question_type.value.replace("_", " "),
        accuracy="not enough answers yet"
        if stats.accuracy_pct is None
        else f"about {stats.accuracy_pct}%",
        error_tag="none yet" if stats.error_tag is None else _TAG_MEANING[stats.error_tag],
    )
    return prompt.system, user.strip()


def tip_cache_key(stats: TipStats) -> str:
    return ":".join(
        (
            load_tip_prompt().version,
            stats.question_type.value,
            "-" if stats.accuracy_pct is None else str(stats.accuracy_pct),
            "-" if stats.error_tag is None else stats.error_tag.value,
        )
    )


class TipWriter:
    """Writes the tip with the LLM, or returns the static tip when that fails."""

    def __init__(self, llm: StructuredLLM | None, *, model: str) -> None:
        self.llm = llm if model else None  # no LLM_MODEL_EXPLAINER means no LLM calls
        self.model = model

    def tip(self, stats: TipStats) -> str:
        if self.llm is None:
            return STATIC_TIPS[stats.error_tag]
        system, user = render_tip_prompt(stats)
        try:
            reply = self.llm.generate_structured(
                StudyTip,
                system,
                user,
                model=self.model,
                temperature=TEMPERATURE,
                max_tokens=MAX_TOKENS,
                cache_key=tip_cache_key(stats),
                learner_path=True,
                cache_ttl=CACHE_TTL,
            )
        except Exception as exc:  # learner path: any LLM problem means the static tip (§10)
            logger.warning("tip llm call failed error=%s", type(exc).__name__)
            return STATIC_TIPS[stats.error_tag]
        return reply.tip


def default_tip_writer() -> TipWriter:
    """From env (``LLM_*``), per request: the explainer model writes the tip."""
    settings = load_llm_settings()
    llm: StructuredLLM | None = None
    if settings.provider and settings.model_explainer:
        try:
            llm = create_llm_client(settings)
        except Exception as exc:  # a broken LLM setup must not break the dashboard
            logger.warning("tip LLM disabled: %s: %s", type(exc).__name__, exc)
    return TipWriter(llm, model=settings.model_explainer)


Tips = Annotated[TipWriter, Depends(default_tip_writer)]


# --------------------------------------------------------------------------- queries


def _open_sets(db: Cursor, user_id: UUID, *, module: str = "listening") -> list[PracticeSet]:
    """Sections of published tests for ``module`` that no attempt includes, newest first."""
    db.execute(
        """SELECT s.test_id,s.section_no,g.type FROM sections s
        JOIN tests t ON t.id=s.test_id JOIN question_groups g ON g.section_id=s.id
        WHERE t.status='published' AND t.module=%s AND NOT EXISTS (SELECT 1 FROM attempts a
            WHERE a.user_id=%s AND a.test_id=s.test_id AND s.section_no=ANY(a.section_nos))
        ORDER BY t.created_at DESC,t.id,s.section_no,g.position""",
        (module, user_id),
    )
    sets: dict[tuple[UUID, int], list[QuestionType]] = {}
    for row in db.fetchall():
        types = sets.setdefault((row["test_id"], row["section_no"]), [])
        if QuestionType(row["type"]) not in types:
            types.append(QuestionType(row["type"]))
    return [PracticeSet(test, section, tuple(types)) for (test, section), types in sets.items()]


def _type_stats(
    db: Cursor, user_id: UUID, *, module: str = "listening"
) -> dict[QuestionType, TypeStats]:
    db.execute(
        """SELECT question_type,attempted,correct FROM user_type_stats
        WHERE user_id=%s AND module=%s""",
        (user_id, module),
    )
    return {
        QuestionType(row["question_type"]): TypeStats(row["attempted"], row["correct"])
        for row in db.fetchall()
    }


def _error_counts(
    db: Cursor, user_id: UUID, question_type: QuestionType, *, module: str = "listening"
) -> dict[str, int]:
    """Error tags of the learner's answers of one type in ``module``, from processed attempts."""
    db.execute(
        """SELECT tag,count(*) AS n FROM attempts t
        JOIN tests tst ON tst.id=t.test_id
        JOIN progress_processed_attempts p ON p.attempt_id=t.id
        JOIN answers a ON a.attempt_id=t.id JOIN questions q ON q.id=a.question_id
        JOIN question_groups g ON g.id=q.group_id CROSS JOIN LATERAL unnest(a.error_tags) tag
        WHERE t.user_id=%s AND tst.module=%s AND g.type=%s GROUP BY tag""",
        (user_id, module, question_type.value),
    )
    return {row["tag"]: row["n"] for row in db.fetchall()}


def recommend(
    db: Cursor, user_id: UUID, tips: TipWriter, *, module: str = "listening"
) -> list[Recommendation]:
    sets = _open_sets(db, user_id, module=module)
    stats = _type_stats(db, user_id, module=module)
    chosen = choose_type((kind for item in sets for kind in item.question_types), stats)
    if chosen is None:
        return []
    question_type, reason = chosen
    error_tag = top_error_tag(_error_counts(db, user_id, question_type, module=module))
    tip = tips.tip(tip_stats(question_type, stats.get(question_type), error_tag))
    return [
        Recommendation(
            test_id=item.test_id,
            section_no=item.section_no,
            question_type=question_type,
            question_types=list(item.question_types),
            reason=reason,
            tip=tip,
        )
        for item in pick_sets(sets, question_type)
    ]
