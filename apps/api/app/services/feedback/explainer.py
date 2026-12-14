"""LLM explanations for wrong and blank answers (MASTER_CONTEXT §6, §10, §11; L-29).

    explainer = Explainer(llm, model=settings.model_explainer)
    result = explainer.explain(context, lang="en")

* The LLM gets the question, the learner's answer, the correct answer, the evidence quote,
  the transcript window (20 s either side of the evidence) and the Rule Book rule for the
  reason code. Temperature 0.3 (§10). It returns an ``Explanation`` (§6).
* Code checks every reply (``check_explanation``). The reply is thrown away if it states a
  different correct answer, never names the correct answer, or quotes words that are not in
  the transcript window (P5).
* If the LLM is off, fails, or its reply is thrown away, the learner gets
  ``fallback_explanation``: a fixed template with the correct answer, the evidence quote and
  the reason (§11).
* Replies are cached in ``llm_cache`` by question, normalized response, prompt version and
  language, through the L-33 helper behind ``generate_structured(cache_key=...)``.

The explainer never decides a mark. ``reason_code`` comes from the grader and is an input (P1).
"""

import json
import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from functools import cache
from pathlib import Path
from string import Template
from typing import Any, Literal, get_args
from uuid import UUID

from listening_core.grading.normalize import normalize
from listening_core.grading.numbers import number_forms
from listening_core.llm.client import StructuredLLM
from listening_core.schemas.feedback import ErrorTag, Explanation
from listening_core.schemas.grading import ReasonCode
from listening_core.schemas.question_bank import (
    Evidence,
    Option,
    QuestionType,
    WordLimit,
    is_text_answer,
)
from listening_core.schemas.transcript import Transcript
from listening_core.transcripts import DEFAULT_WINDOW_PAD_S, find_quote, full_text, get_window

logger = logging.getLogger("app.feedback")

Lang = Literal["en", "bn"]
LANGS: tuple[Lang, ...] = get_args(Lang)

TEMPERATURE = 0.3  # §10: explainer 0.3
MAX_TOKENS = 800  # room for 2-4 sentences, also in Bangla
CACHE_TTL = timedelta(days=30)  # published questions never change; the prompt version is in the key
FALLBACK_VERSION = "fallback.v1"
MAX_EXPLANATION_CHARS = 1200
MIN_CHECKED_QUOTE_WORDS = 4  # shorter quoted bits are answers or labels, not transcript quotes

LANGUAGE_INSTRUCTIONS: Mapping[Lang, str] = {
    "en": "Language: write in clear, simple English that a B1 learner can follow.",
    "bn": (
        "Language: write why_wrong, where_in_audio and tip in Bangla (Bengali script). Keep "
        "IELTS technical terms in English, for example distractor, paraphrase, signpost, "
        "word limit, plural and spelling."
    ),
}

# The rule an explanation may cite, by reason code. Quoted from docs/rulebook/grading.md
# because the API image does not ship docs/. A test checks that each quote still appears
# word for word in the Rule Book under its ID.
RULE_BLANK = ("R-GRD-04", "A blank answer scores 0.")
RULE_WORD_LIMIT = (
    "R-GRD-13",
    "If the count is greater than `max_words`, the result is `exceeds_word_limit` and 0 marks, "
    "even if the correct words are inside the response.",
)
RULE_TEXT_MATCH = (
    "R-GRD-20",
    "A text response is correct only if its normalised form equals one item of the accepted set.",
)
RULE_PLURAL = (
    "R-GRD-24",
    "A response that matches an accepted answer except for a plural or singular ending "
    "(`s` or `es`) is `plural_mismatch` and scores 0.",
)
RULE_SPELLING = (
    "R-GRD-25",
    "Spelling must be exactly right. A response within a small edit distance "
    "(Damerau-Levenshtein) of an accepted answer is tagged `spelling_near_miss` and scores 0",
)
RULE_CHOICE = (
    "R-GRD-30",
    "A choice response is converted to upper case and compared with the option keys of the group.",
)
RULE_INVALID_OPTION = (
    "R-GRD-30",
    "A key that is not one of the group's options is `invalid_option` and scores 0.",
)
RULE_MCQ_MULTI = (
    "R-GRD-31",
    "An `mcq_multi` group is graded as a set. Each distinct correct letter among the group's "
    "responses earns 1 mark.",
)

# Rule-based tags from §11. For these reason codes the tag is certain, so it overrides the LLM.
RULE_TAGS: Mapping[ReasonCode, ErrorTag] = {
    ReasonCode.SPELLING_NEAR_MISS: ErrorTag.SPELLING,
    ReasonCode.PLURAL_MISMATCH: ErrorTag.PLURAL,
    ReasonCode.EXCEEDS_WORD_LIMIT: ErrorTag.WORD_LIMIT,
    ReasonCode.BLANK: ErrorTag.BLANK,
}

_FALLBACK_WHY: Mapping[ReasonCode, str] = {
    ReasonCode.BLANK: (
        "You left this question blank, so it scores 0. The correct answer is {answer}."
    ),
    ReasonCode.WRONG: (
        "Your answer {response} does not match what the speaker says. "
        "The correct answer is {answer}."
    ),
    ReasonCode.SPELLING_NEAR_MISS: (
        "Your answer {response} is close, but the spelling must be exactly right to score. "
        "The correct answer is {answer}."
    ),
    ReasonCode.PLURAL_MISMATCH: (
        "Your answer {response} has the wrong singular or plural form, so it scores 0. "
        "The correct answer is {answer}."
    ),
    ReasonCode.EXCEEDS_WORD_LIMIT: (
        "Your answer {response} has more words than the instructions allow, so it scores 0. "
        "The correct answer is {answer}."
    ),
    ReasonCode.INVALID_OPTION: (
        "Your answer {response} is not one of the options. The correct answer is {answer}."
    ),
}
_FALLBACK_TIPS: Mapping[ReasonCode, str] = {
    ReasonCode.BLANK: "Always write an answer: a guess can score, a blank never does.",
    ReasonCode.WRONG: (
        "Before the audio starts, underline the key words in the question and listen for "
        "words with the same meaning."
    ),
    ReasonCode.SPELLING_NEAR_MISS: (
        "Check the spelling of names and of any word the speaker spells out letter by letter."
    ),
    ReasonCode.PLURAL_MISMATCH: (
        "Listen for whether the speaker means one thing or more than one, and write the "
        "exact form you hear."
    ),
    ReasonCode.EXCEEDS_WORD_LIMIT: (
        "Count your words against the instructions and write only the words that answer "
        "the question."
    ),
    ReasonCode.INVALID_OPTION: "Write only one of the option letters you are given.",
}

# "The correct answer is X", "Correct answer: X", "the right answers are B and D". X is a
# double-quoted span, or plain text up to the end of the clause (7.50 and 1,000 stay whole).
_CLAIM = re.compile(
    r"\b(?:correct|right)\s+answers?"
    r"(?:\s*:|\s+(?:is|was|are|were|would\s+be|should\s+be|should\s+have\s+been)\b:?)\s*"
    r"(?P<claim>\"[^\"\n]{1,120}\"|\u201c[^\u201d\n]{1,120}\u201d"
    r"|(?:[^\s.,;!?\n\"\u201c]|[.,](?=\d))(?:[^.,;!?\n]|[.,](?=\d)){0,119})",
    re.IGNORECASE,
)
_QUOTE = re.compile(r"\"(?P<a>[^\"\n]+)\"|\u201c(?P<b>[^\u201d\n]+)\u201d")
_QUOTE_MARKS = "\"'\u2018\u2019\u201c\u201d "
_OPTION_KEY = re.compile(r"(?<![\w'\u2019])([A-Z])(?![\w'\u2019])")


# --------------------------------------------------------------------------- prompt file

_PROMPT_FILE = Path(__file__).with_name("prompts") / "explain.v1.md"
_FRONT_MATTER = re.compile(r"\A---\s*\n(?P<header>.*?)\n---\s*\n(?P<body>.*)\Z", re.DOTALL)
_HEADER_FIELD = re.compile(r"(?m)^(name|version|inputs):\s*(.+?)\s*$")
_USER_MARKER = "<!-- user-prompt -->"


@dataclass(frozen=True)
class PromptFile:
    name: str
    version: int
    inputs: tuple[str, ...]
    system: Template
    user: Template

    @property
    def tag(self) -> str:
        """The ``prompt_version`` stored with each explanation, e.g. ``explain.v1``."""
        return f"{self.name}.v{self.version}"


@cache
def load_prompt() -> PromptFile:
    content = _PROMPT_FILE.read_text(encoding="utf-8")
    match = _FRONT_MATTER.match(content)
    if match is None:
        raise ValueError(f"{_PROMPT_FILE.name} must start with front matter")
    header = dict(_HEADER_FIELD.findall(match.group("header")))
    if "name" not in header or not header.get("version", "").isdecimal():
        raise ValueError(f"{_PROMPT_FILE.name} front matter needs a name and a numeric version")
    body = match.group("body")
    if body.count(_USER_MARKER) != 1:
        raise ValueError(f"{_PROMPT_FILE.name} must contain exactly one user-prompt marker")
    system, user = body.split(_USER_MARKER)
    inputs = tuple(item.strip() for item in header.get("inputs", "").split(",") if item.strip())
    return PromptFile(
        header["name"],
        int(header["version"]),
        inputs,
        Template(system.strip()),
        Template(user.strip()),
    )


PROMPT_VERSION = load_prompt().tag


# --------------------------------------------------------------------------- context


@dataclass(frozen=True)
class ExplainContext:
    """One wrong or blank answer of a submitted attempt, with what the explainer needs."""

    question_id: UUID
    question_type: QuestionType
    prompt: Mapping[str, Any]  # questions.prompt: {"label"}, {"stem"} or {"item"}
    instructions: str
    word_limit: WordLimit | None
    options: tuple[Option, ...]
    response: str | None  # the learner's text or option key; None when nothing was saved
    # Text types: the key. Choice types: the correct option keys (mcq_multi: the whole group).
    correct_answers: tuple[str, ...]
    accepted_answers: tuple[str, ...]
    evidence: Evidence
    distractor_note: str | None
    reason_code: ReasonCode
    stored_tags: tuple[str, ...] = ()  # answers.error_tags, once the tagger (L-30) has run
    transcript: Transcript | None = field(default=None, repr=False)

    @property
    def is_text(self) -> bool:
        return is_text_answer(self.question_type)

    @property
    def normalized_response(self) -> str:
        if not self.response:
            return ""
        return normalize(self.response) if self.is_text else self.response.strip().upper()

    @property
    def known_tag(self) -> ErrorTag | None:
        """The tag code can be sure of: the §11 rule for the reason code, else a stored tag."""
        if self.reason_code in RULE_TAGS:
            return RULE_TAGS[self.reason_code]
        for tag in self.stored_tags:
            try:
                return ErrorTag(tag)
            except ValueError:
                continue
        return None

    def window(self) -> Transcript | None:
        """The transcript segments within 20 s of the evidence, or None when there are none."""
        if self.transcript is None:
            return None
        segments = get_window(
            self.transcript, self.evidence.start_s, self.evidence.end_s, DEFAULT_WINDOW_PAD_S
        )
        return self.transcript.model_copy(update={"segments": segments}) if segments else None


@dataclass(frozen=True)
class ExplainResult:
    explanation: Explanation
    lang: Lang  # the language the explanation is written in
    model: str | None  # None for the fallback template
    prompt_version: str  # PROMPT_VERSION, or FALLBACK_VERSION for the template
    fallback_reason: str | None = None  # why the LLM reply was not used


def rulebook_rule(reason: ReasonCode, question_type: QuestionType) -> tuple[str, str]:
    """``(rule_id, text)`` of the Rule Book rule behind a reason code."""
    match reason:
        case ReasonCode.BLANK:
            return RULE_BLANK
        case ReasonCode.EXCEEDS_WORD_LIMIT:
            return RULE_WORD_LIMIT
        case ReasonCode.PLURAL_MISMATCH:
            return RULE_PLURAL
        case ReasonCode.SPELLING_NEAR_MISS:
            return RULE_SPELLING
        case ReasonCode.INVALID_OPTION:
            return RULE_INVALID_OPTION
    if question_type == QuestionType.MCQ_MULTI:
        return RULE_MCQ_MULTI
    return RULE_TEXT_MATCH if is_text_answer(question_type) else RULE_CHOICE


def cache_key(context: ExplainContext, lang: Lang) -> str:
    """Cache input (§11): question, normalized response, prompt version and language.

    The reason code is added because the prompt depends on it, and for matching and
    mcq_multi the same letter can be marked differently depending on the other slots.
    """
    return json.dumps(
        [
            "feedback",
            PROMPT_VERSION,
            str(context.question_id),
            context.normalized_response,
            lang,
            context.reason_code.value,
        ],
        ensure_ascii=False,
    )


@dataclass(frozen=True)
class RenderedPrompt:
    system: str
    user: str


def render_prompt(context: ExplainContext, lang: Lang) -> RenderedPrompt:
    """System prompt from the file plus the language rule; all learner data goes in ``user``."""
    prompt = load_prompt()
    window = context.window()
    rule_id, rule_text = rulebook_rule(context.reason_code, context.question_type)
    known_tag = context.known_tag
    others = [a for a in context.accepted_answers if a not in context.correct_answers]
    user = prompt.user.substitute(
        question_type=context.question_type.value,
        instructions=" ".join(context.instructions.split()),
        word_limit=_word_limit(context.word_limit),
        question=_quoted(question_text(context.prompt)),
        options="\n".join(f"{o.key}: {o.text}" for o in context.options) or "(none)",
        learner_answer=_quoted(context.response) if context.normalized_response else "(blank)",
        reason_code=context.reason_code.value,
        correct_answer=display_correct(context),
        accepted_answers=", ".join(_quoted(a) for a in others) or "(none)",
        evidence_time=_time_range(context.evidence),
        evidence_quote=_quoted(context.evidence.quote),
        distractor_note=context.distractor_note or "(none)",
        rulebook=f"{rule_id}: {rule_text}",
        error_tag=known_tag.value if known_tag else "(none: choose the most likely)",
        transcript_window=full_text(window) if window else "",
    )
    return RenderedPrompt(prompt.system.substitute(language=LANGUAGE_INSTRUCTIONS[lang]), user)


def question_text(prompt: Mapping[str, Any]) -> str:
    for key in ("label", "stem", "item"):
        value = prompt.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return json.dumps(prompt, ensure_ascii=False, sort_keys=True)


def display_correct(context: ExplainContext) -> str:
    """The correct answer as the learner should read it: ``"Greenwood"`` or ``B (the gym)``."""
    if context.is_text:
        return " / ".join(f'"{answer}"' for answer in context.correct_answers)
    texts = {option.key.upper(): option.text for option in context.options}
    shown = [
        f"{key} ({texts[key.upper()]})" if texts.get(key.upper()) else key
        for key in context.correct_answers
    ]
    return " and ".join(shown)


def _word_limit(limit: WordLimit | None) -> str:
    if limit is None:
        return "(none)"
    words = f"{limit.max_words} word" + ("s" if limit.max_words != 1 else "")
    return f"{words} and/or a number" if limit.allow_number else words


def _quoted(value: str | None) -> str:
    """A JSON string literal, so learner text cannot break out of its line or quotes."""
    return json.dumps(value or "", ensure_ascii=False)


def _mmss(seconds: float) -> str:
    minutes, rest = divmod(int(max(0.0, seconds)), 60)
    return f"{minutes:02d}:{rest:02d}"


def _time_range(evidence: Evidence) -> str:
    return f"{_mmss(evidence.start_s)}-{_mmss(evidence.end_s)}"


# --------------------------------------------------------------------------- post-checks


def check_explanation(explanation: Explanation, context: ExplainContext) -> str | None:
    """Return why an LLM explanation must be discarded, or None when it can be shown."""
    parts = (explanation.why_wrong, explanation.where_in_audio, explanation.tip)
    if any(not part.strip() for part in parts):
        return "empty_field"
    text = " ".join(parts)
    if len(text) > MAX_EXPLANATION_CHARS:
        return "too_long"
    claims = [match.group("claim") for match in _CLAIM.finditer(text)]
    if not all(_claim_matches_key(claim, context) for claim in claims):
        return "contradicts_answer_key"
    if not claims and not _mentions_answer(text, context):
        return "missing_correct_answer"
    if not _quotes_in_window(text, context):
        return "quote_not_in_transcript"
    return None


def _text_forms(context: ExplainContext) -> set[str]:
    answers = (*context.correct_answers, *context.accepted_answers)
    return {form for answer in answers for form in number_forms(normalize(answer)) if form}


def _contains(text: str, phrase: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text) is not None


def _contains_any(text: str, phrases: Iterable[str]) -> bool:
    return any(_contains(text, phrase) for phrase in phrases)


def _option_texts(context: ExplainContext, keys: Iterable[str]) -> set[str]:
    wanted = {key.upper() for key in keys}
    return {
        normalize(option.text)
        for option in context.options
        if option.key.upper() in wanted and normalize(option.text)
    }


def _claim_matches_key(claim: str, context: ExplainContext) -> bool:
    claim = claim.strip(_QUOTE_MARKS)
    if context.is_text:
        return _contains_any(normalize(claim), _text_forms(context))
    correct = {key.upper() for key in context.correct_answers}
    keys = {option.key.upper() for option in context.options}
    named = set(_OPTION_KEY.findall(claim)) & keys
    if named:
        return named <= correct
    wrong_keys = keys - correct
    claimed = normalize(claim)
    return _contains_any(claimed, _option_texts(context, correct)) and not _contains_any(
        claimed, _option_texts(context, wrong_keys)
    )


def _mentions_answer(text: str, context: ExplainContext) -> bool:
    if context.is_text:
        return _contains_any(normalize(text), _text_forms(context))
    for key in context.correct_answers:
        letter = re.escape(key.upper())
        pattern = (
            rf"(?i:\b(?:option|letter|answer|choice))\s+[\"'\u201c\u2018(]?{letter}(?![\w'\u2019])"
            rf"|\({letter}\)|[\"\u201c]{letter}[\"\u201d]"
        )
        if re.search(pattern, text):
            return True
    return _contains_any(normalize(text), _option_texts(context, context.correct_answers))


def _quotes_in_window(text: str, context: ExplainContext) -> bool:
    """Every quoted passage of 4+ words must be in the transcript window (P5)."""
    known = {
        normalize(value)
        for value in (
            context.response or "",
            question_text(context.prompt),
            *(option.text for option in context.options),
            *context.correct_answers,
            *context.accepted_answers,
        )
        if value
    }
    window = context.window()
    for match in _QUOTE.finditer(text):
        quote = match.group("a") or match.group("b")
        if len(quote.split()) < MIN_CHECKED_QUOTE_WORDS or normalize(quote) in known:
            continue
        if window is None or find_quote(window, quote) is None:
            return False
    return True


# --------------------------------------------------------------------------- fallback


def fallback_explanation(context: ExplainContext) -> Explanation:
    """Deterministic English template: correct answer, evidence quote and reason (§11)."""
    reason = context.reason_code if context.reason_code in _FALLBACK_WHY else ReasonCode.WRONG
    if reason != ReasonCode.BLANK and not context.normalized_response:
        reason = ReasonCode.BLANK
    why = _FALLBACK_WHY[reason].format(
        response=f'"{(context.response or "").strip()}"', answer=display_correct(context)
    )
    where = (
        f"The answer is at {_time_range(context.evidence)} in the recording, where you hear: "
        f'"{context.evidence.quote}"'
    )
    return Explanation(
        why_wrong=why,
        where_in_audio=where,
        tip=_FALLBACK_TIPS[reason],
        error_tag=context.known_tag or ErrorTag.OTHER,
    )


# --------------------------------------------------------------------------- explainer


class Explainer:
    """Explains one answer with the LLM, or with the fallback template when that fails."""

    def __init__(self, llm: StructuredLLM | None, *, model: str) -> None:
        self.llm = llm if model else None  # no LLM_MODEL_EXPLAINER means no LLM calls
        self.model = model

    def explain(self, context: ExplainContext, lang: Lang = "en") -> ExplainResult:
        if lang not in LANGS:
            raise ValueError(f"unsupported feedback language {lang!r}")
        if self.llm is None:
            return self._fallback(context, "llm_disabled")
        if context.window() is None:
            return self._fallback(context, "no_transcript_window")
        prompt = render_prompt(context, lang)
        try:
            reply = self.llm.generate_structured(
                Explanation,
                prompt.system,
                prompt.user,
                model=self.model,
                temperature=TEMPERATURE,
                max_tokens=MAX_TOKENS,
                cache_key=cache_key(context, lang),
                learner_path=True,
                cache_ttl=CACHE_TTL,
            )
        except Exception as exc:  # learner path: any LLM problem means the fallback (§10)
            logger.warning(
                "explanation llm call failed question=%s error=%s",
                context.question_id,
                type(exc).__name__,
            )
            return self._fallback(context, "llm_error")
        problem = check_explanation(reply, context)
        if problem is not None:
            logger.warning(
                "explanation discarded question=%s reason=%s", context.question_id, problem
            )
            return self._fallback(context, problem)
        known_tag = context.known_tag
        if known_tag is not None and reply.error_tag != known_tag:
            reply = reply.model_copy(update={"error_tag": known_tag})
        return ExplainResult(reply, lang, self.model, PROMPT_VERSION)

    @staticmethod
    def _fallback(context: ExplainContext, reason: str) -> ExplainResult:
        # The template is English only: there is no reviewed Bangla template yet.
        return ExplainResult(fallback_explanation(context), "en", None, FALLBACK_VERSION, reason)
