"""Explainer evaluation runner with programmatic checks and optional LLM judge (L-44).

Note on live explainer prompt parity: because MASTER_CONTEXT §2 forbids ``apps/pipeline``
from importing ``apps/api``, ``render_explain_prompt`` renders ``explain.v2.md`` directly
with a simplified ``rulebook`` line (``"Reason code: <value>"``) and a generic ``error_tag``
placeholder instead of calling ``apps/api``'s production ``render_prompt`` (which injects
exact Rule Book snippets). Production also never asks the LLM about a reused letter or an
answer that is not an option (it uses its fixed template), while this eval does. Live
explainer scores therefore measure a slightly weaker prompt than learners receive until
shared prompt rendering is moved into ``libs/core`` as a separate follow-up.
"""

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from string import Template
from typing import Any
from uuid import UUID, uuid5

from pydantic import TypeAdapter
from rapidfuzz import fuzz

from evals.schemas import (
    ExplainerCase,
    ExplainerCaseFailure,
    ExplainerMetrics,
    JudgeVerdict,
)
from listening_core.grading.normalize import normalize
from listening_core.grading.text_match import match_text
from listening_core.llm.client import StructuredLLM
from listening_core.llm.fake import FakeCall, FakeLLMClient
from listening_core.schemas.feedback import Explanation
from listening_core.schemas.question_bank import is_text_answer
from listening_core.schemas.transcript import Segment, Transcript
from listening_core.transcripts import DEFAULT_WINDOW_PAD_S, full_text, get_window

DEFAULT_EXPLAINER_DATA = Path(__file__).with_name("data") / "explainer_cases.yaml"
_REPO_ROOT = Path(__file__).resolve().parents[3]
_EXPLAIN_PROMPT_FILE = (
    _REPO_ROOT / "apps" / "api" / "app" / "services" / "feedback" / "prompts" / "explain.v2.md"
)
_NAMESPACE = UUID("31b0e1bc-53a4-4f17-9d1a-88b6d5a20044")

EXPLAINER_TEMPERATURE = 0.3  # MASTER_CONTEXT §10
EXPLAINER_MAX_TOKENS = 800
JUDGE_TEMPERATURE = 0.0
JUDGE_MAX_TOKENS = 250
JUDGE_PASS_SCORE = 0.7

MIN_EXPLANATION_CHARS = 40
MAX_EXPLANATION_CHARS = 1200  # aligned with explainer.py
MAX_FIELD_CHARS = 600
EVIDENCE_FUZZY_THRESHOLD = 80.0

_FRONT_MATTER = re.compile(r"\A---\s*\n(?P<header>.*?)\n---\s*\n(?P<body>.*)\Z", re.DOTALL)
_HEADER_FIELD = re.compile(r"(?m)^(name|version):\s*(\S+)\s*$")
_USER_MARKER = "<!-- user-prompt -->"

_CLAIM_PATTERN = re.compile(
    r"(?:the\s+)?(?:correct|right)\s+answers?\s+(?:is|are|was|were)\s+"
    r'(?:"(?P<quoted>[^"\n]+)"|(?P<plain>[A-Za-z0-9][A-Za-z0-9\s\'-]{0,60}?)(?=[.,;!?\n]|$))',
    re.IGNORECASE,
)
_CONTRADICTORY_AFFIRMATION = re.compile(
    r"\b(?:your\s+(?:answer|response|choice|spelling)\s+(?:is|was)\s+(?:also\s+)?"
    r"(?:correct|right|accepted|acceptable|valid)"
    r"|your\s+(?:answer|response|choice)\s+(?:also\s+)?(?:works|gets\s+the\s+mark|scores)"
    r"|(?:both|either)\s+(?:answers?|options?|spellings?)\s+(?:are|is)\s+(?:correct|right|accepted)"
    r"|you\s+(?:got|had)\s+(?:it|that)\s+right"
    r"|well\s+done|good\s+job|great\s+job)\b"
    r"|আপনার\s+উত্তর\s+সঠিক|আপনি\s+ঠিক\s+লিখেছেন",
    re.IGNORECASE,
)
_LEARNER_REFERENCE = re.compile(
    r"\byour\s+(?:own\s+)?(?:answers?|spelling|version|choice|option|response|guess)\b"
    r"|\bwhat\s+you\s+(?:wrote|write|chose|choose|picked|selected|put|gave|entered)\b"
    r"|আপনার\s*(?:উত্তর|বানান|লেখা)|আপনি\s+যা\s+লিখেছেন",
    re.IGNORECASE,
)
_LETTER_FOLLOWERS = frozenset(
    {"is", "was", "are", "were", "and", "or", "also", "seems", "sounds", "would", "could"}
)
_LANGUAGE_INSTRUCTIONS: Mapping[str, str] = {
    "en": "Language: write in clear, simple English that a B1 learner can follow.",
    "bn": (
        "Language: write why_wrong, where_in_audio and tip in Bangla (Bengali script). Keep "
        "IELTS technical terms in English. Still write the sentence "
        'The correct answer is "<correct answer>". in English, exactly in that form.'
    ),
}

_JUDGE_SYSTEM = """You are a strict IELTS Listening QA judge evaluating an automated tutor's
explanation for a learner's mistake. Score whether the explanation is:
1. faithful: grounded ONLY in the transcript window and answer key, with no fabricated quotes
   or contradictions of the official key.
2. helpful: clear, concise, and actionable for an IELTS learner.
Return a JudgeVerdict JSON object with faithful (bool), helpful (bool), score (0.0..1.0), and
a one-sentence reason."""


@dataclass(frozen=True)
class CheckOutcome:
    mentions_correct_answer: bool
    references_evidence: bool
    no_contradiction: bool
    within_length_limits: bool
    no_wrong_answer_named: bool
    details: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return (
            self.mentions_correct_answer
            and self.references_evidence
            and self.no_contradiction
            and self.within_length_limits
            and self.no_wrong_answer_named
        )

    def failed_names(self) -> list[str]:
        names: list[str] = []
        if not self.mentions_correct_answer:
            names.append("mentions_correct_answer")
        if not self.references_evidence:
            names.append("references_evidence")
        if not self.no_contradiction:
            names.append("no_contradiction")
        if not self.within_length_limits:
            names.append("within_length_limits")
        if not self.no_wrong_answer_named:
            names.append("no_wrong_answer_named")
        return names


def load_explainer_cases(path: Path = DEFAULT_EXPLAINER_DATA) -> list[ExplainerCase]:
    """Load golden explainer cases from JSON-subset YAML 1.2 without external YAML dependencies."""
    return TypeAdapter(list[ExplainerCase]).validate_json(path.read_bytes())


@cache
def _load_explain_prompt() -> tuple[str, Template, Template]:
    content = _EXPLAIN_PROMPT_FILE.read_text(encoding="utf-8")
    match = _FRONT_MATTER.match(content)
    if match is None:
        raise ValueError(f"{_EXPLAIN_PROMPT_FILE.name} must start with front matter")
    header = dict(_HEADER_FIELD.findall(match.group("header")))
    if "name" not in header or not header.get("version", "").isdecimal():
        raise ValueError(f"{_EXPLAIN_PROMPT_FILE.name} front matter needs name and version")
    body = match.group("body")
    if body.count(_USER_MARKER) != 1:
        raise ValueError(f"{_EXPLAIN_PROMPT_FILE.name} needs one user-prompt marker")
    system, user = body.split(_USER_MARKER)
    version_tag = f"{header['name']}.v{header['version']}"
    return version_tag, Template(system.strip()), Template(user.strip())


def build_transcript(case: ExplainerCase) -> Transcript:
    audio_id = uuid5(_NAMESPACE, f"audio:{case.id}")
    return Transcript(
        audio_id=audio_id,
        source="script_aligned",
        segments=[
            Segment(
                start_s=turn.start_s,
                end_s=turn.end_s,
                speaker=turn.speaker,
                text=turn.text,
                words=[],
            )
            for turn in case.transcript
        ],
    )


def render_explain_prompt(case: ExplainerCase) -> tuple[str, str, str]:
    """Render ``explain.v2.md`` for one evaluation case without importing ``apps/api``.

    Uses a simplified ``rulebook`` value and a generic ``error_tag`` placeholder to preserve
    the MASTER_CONTEXT §2 import boundary.
    """
    version_tag, system_tmpl, user_tmpl = _load_explain_prompt()
    transcript = build_transcript(case)
    window_segments = get_window(
        transcript, case.evidence.start_s, case.evidence.end_s, DEFAULT_WINDOW_PAD_S
    )
    window_transcript = (
        transcript.model_copy(update={"segments": window_segments}) if window_segments else None
    )
    if is_text_answer(case.question_type):
        correct_display = f'"{case.correct_answer}"'
    else:
        opt_map = {opt.key.upper(): opt.text for opt in case.options or ()}
        key_upper = case.correct_answer.upper()
        correct_display = (
            f"{key_upper} ({opt_map[key_upper]})" if opt_map.get(key_upper) else key_upper
        )
    others = [a for a in case.accepted_answers if a != case.correct_answer]
    word_limit_str = "(none)"
    if case.word_limit is not None:
        n = case.word_limit.max_words
        words = f"{n} word" + ("s" if n != 1 else "")
        word_limit_str = f"{words} and/or a number" if case.word_limit.allow_number else words
    prompt_text = next(
        (str(v) for k in ("label", "stem", "item") if (v := case.prompt.get(k))),
        json.dumps(case.prompt, ensure_ascii=False, sort_keys=True),
    )
    system = system_tmpl.substitute(language=_LANGUAGE_INSTRUCTIONS[case.lang])
    user = user_tmpl.substitute(
        question_type=case.question_type.value,
        instructions=" ".join(case.instructions.split()),
        word_limit=word_limit_str,
        question=json.dumps(prompt_text, ensure_ascii=False),
        options="\n".join(f"{o.key}: {o.text}" for o in case.options or ()) or "(none)",
        learner_answer=(
            json.dumps(case.learner_answer, ensure_ascii=False)
            if (case.learner_answer or "").strip()
            else "(blank)"
        ),
        reason_code=case.reason_code.value,
        correct_answer=correct_display,
        accepted_answers=", ".join(json.dumps(a, ensure_ascii=False) for a in others) or "(none)",
        evidence_time=_time_range(case.evidence.start_s, case.evidence.end_s),
        evidence_quote=json.dumps(case.evidence.quote, ensure_ascii=False),
        distractor_note=case.distractor_note or "(none)",
        rulebook=f"Reason code: {case.reason_code.value}",
        error_tag=case.expected_tag.value if case.expected_tag else "(choose from allowed tags)",
        transcript_window=full_text(window_transcript) if window_transcript else "",
    )
    return version_tag, system, user


# --------------------------------------------------------------------------- programmatic checks


def score_explanation(explanation: Explanation, case: ExplainerCase) -> CheckOutcome:
    """Run all deterministic programmatic checks on one ``Explanation``."""
    details: list[str] = []
    full = "\n".join((explanation.why_wrong, explanation.where_in_audio, explanation.tip))

    within_length = _check_length(explanation, details)
    mentions_correct = _check_mentions_correct_answer(explanation.why_wrong, case, details)
    refs_evidence = _check_references_evidence(explanation, case, details)
    no_contra = _check_no_contradiction(full, case, details)
    no_wrong = _check_no_wrong_answer_named(full, case, details)

    return CheckOutcome(
        mentions_correct_answer=mentions_correct,
        references_evidence=refs_evidence,
        no_contradiction=no_contra,
        within_length_limits=within_length,
        no_wrong_answer_named=no_wrong,
        details=tuple(details),
    )


def _check_length(explanation: Explanation, details: list[str]) -> bool:
    fields = {
        "why_wrong": explanation.why_wrong.strip(),
        "where_in_audio": explanation.where_in_audio.strip(),
        "tip": explanation.tip.strip(),
    }
    empty = [name for name, value in fields.items() if not value]
    if empty:
        details.append(f"Empty field(s): {', '.join(empty)}")
        return False
    too_long_fields = [name for name, value in fields.items() if len(value) > MAX_FIELD_CHARS]
    if too_long_fields:
        details.append(f"Field(s) exceed {MAX_FIELD_CHARS} chars: {', '.join(too_long_fields)}")
        return False
    total_chars = sum(len(value) for value in fields.values())
    if total_chars < MIN_EXPLANATION_CHARS:
        details.append(f"Explanation too short ({total_chars} < {MIN_EXPLANATION_CHARS} chars)")
        return False
    if total_chars > MAX_EXPLANATION_CHARS:
        details.append(f"Explanation too long ({total_chars} > {MAX_EXPLANATION_CHARS} chars)")
        return False
    return True


def _check_mentions_correct_answer(text: str, case: ExplainerCase, details: list[str]) -> bool:
    if is_text_answer(case.question_type):
        norm_text = normalize(text)
        candidates = list(dict.fromkeys([case.correct_answer, *case.accepted_answers]))
        for candidate in candidates:
            norm_cand = normalize(candidate)
            if norm_cand and re.search(rf"(?<!\w){re.escape(norm_cand)}(?!\w)", norm_text):
                return True
        details.append(f"Missing correct answer {case.correct_answer!r}")
        return False

    # Choice answer: option key (e.g. "B") must appear as a standalone letter.
    key = case.correct_answer.strip().upper()
    if re.search(rf"(?<![A-Za-z0-9]){re.escape(key)}(?![A-Za-z0-9])", text):
        return True
    details.append(f"Missing correct option letter {key!r}")
    return False


def _check_references_evidence(
    explanation: Explanation, case: ExplainerCase, details: list[str]
) -> bool:
    combined = f"{explanation.where_in_audio}\n{explanation.why_wrong}"
    norm_quote = normalize(case.evidence.quote)
    norm_combined = normalize(combined)
    if norm_quote and norm_quote in norm_combined:
        return True
    if norm_quote and fuzz.partial_ratio(norm_quote, norm_combined) >= EVIDENCE_FUZZY_THRESHOLD:
        return True
    start_mmss = _mmss(case.evidence.start_s)
    end_mmss = _mmss(case.evidence.end_s)
    has_timestamp = start_mmss in combined or end_mmss in combined
    quote_words = [w for w in norm_quote.split() if len(w) >= 4]
    word_hits = sum(1 for w in quote_words if w in norm_combined)
    if has_timestamp and (not quote_words or word_hits >= min(2, len(quote_words))):
        return True
    details.append(
        f"Does not include or reference evidence quote {case.evidence.quote!r} ({start_mmss})"
    )
    return False


def _check_no_contradiction(text: str, case: ExplainerCase, details: list[str]) -> bool:
    if _CONTRADICTORY_AFFIRMATION.search(text):
        details.append("Contradiction: affirms learner's wrong answer")
        return False

    question_id = uuid5(_NAMESPACE, f"q:{case.id}")
    accepted = list(dict.fromkeys([case.correct_answer, *case.accepted_answers]))

    for match in _CLAIM_PATTERN.finditer(text):
        raw_claim = (match.group("quoted") or match.group("plain") or "").strip()
        if not raw_claim:
            continue
        if is_text_answer(case.question_type):
            grade = match_text(raw_claim, accepted, case.word_limit, question_id=question_id)
            if not grade.is_correct:
                details.append(
                    f"Contradiction: claims {raw_claim!r} instead of {case.correct_answer!r}"
                )
                return False
        else:
            # Choice claim may look like "B" or "B (the garden room)".
            letter_match = re.match(r"^\(?([A-Za-z])\)?(?:\s|\(|$)", raw_claim)
            if letter_match is None or letter_match.group(1).upper() != case.correct_answer.upper():
                details.append(
                    f"Contradiction: claims option {raw_claim!r} instead of {case.correct_answer!r}"
                )
                return False
    return True


def _check_no_wrong_answer_named(text: str, case: ExplainerCase, details: list[str]) -> bool:
    """explain.v2: the reply never names the learner's answer. Production rejects such a reply
    (``names_wrong_answer``) and shows its fixed template instead, so this check is the main
    driver of the live fallback rate. A simplified mirror of production's rule: the learner's
    answer itself and references to it ("your answer"); production also catches near misses,
    other numbers and every wrong option."""
    if reference := _LEARNER_REFERENCE.search(text):
        details.append(f"Refers to the learner's answer: {reference.group(0)!r}")
        return False
    answer = (case.learner_answer or "").strip()
    if not answer:
        return True
    if is_text_answer(case.question_type):
        named = re.search(rf"(?<!\w){re.escape(answer)}(?!\w)", text, re.IGNORECASE)
    else:
        options = {option.key.upper(): option.text for option in case.options or ()}
        key = answer.upper()
        named = next(
            (
                m
                for m in re.finditer(rf"(?<![\w']){re.escape(key)}(?![\w'])", text)
                if _is_letter(m)
            ),
            None,
        )
        if named is None and options.get(key):
            named = re.search(rf"(?<!\w){re.escape(options[key])}(?!\w)", text, re.IGNORECASE)
    if named is not None:
        details.append(f"Names the learner's answer {answer!r}")
        return False
    return True


def _is_letter(match: re.Match[str]) -> bool:
    """ "A" and "I" are also English words ("A good way", "I think"). As option letters they
    follow "option" or "letter", or come before a verb or a conjunction ("A is", "A and C")."""
    if match.group(0) not in ("A", "I"):
        return True
    if re.search(r"\b(?:option|letter|choice|answer)\s*$", match.string[: match.start()], re.I):
        return True
    word = re.match(r"\s+([a-z]+)", match.string[match.end() :])
    return word is None or word.group(1) in _LETTER_FOLLOWERS


# --------------------------------------------------------------------------- evaluation runner


def make_fake_explainer_client(case: ExplainerCase) -> FakeLLMClient:
    """Deterministic ``FakeLLMClient`` returning ``case.fake_explanation``."""
    return FakeLLMClient({"Explanation": lambda _call: case.fake_explanation})


def make_fake_judge_client() -> FakeLLMClient:
    """Deterministic ``FakeLLMClient`` for optional ``--llm-judge`` in ``--fake`` mode."""

    def respond(_call: FakeCall) -> dict[str, Any]:
        return {
            "faithful": True,
            "helpful": True,
            "score": 0.95,
            "reason": "Synthetic stub judge: grounded in transcript and clear.",
        }

    return FakeLLMClient({"JudgeVerdict": respond})


def _judge_explanation(
    judge_llm: StructuredLLM,
    case: ExplainerCase,
    explanation: Explanation,
    *,
    model: str,
) -> JudgeVerdict:
    user = (
        f"Question: {json.dumps(case.prompt, ensure_ascii=False)}\n"
        f"Learner answer: {case.learner_answer!r}\n"
        f"Correct answer: {case.correct_answer!r}\n"
        f"Evidence quote: {case.evidence.quote!r}\n"
        f"Explanation JSON: {explanation.model_dump_json()}"
    )
    return judge_llm.generate_structured(
        JudgeVerdict,
        _JUDGE_SYSTEM,
        user,
        model=model,
        temperature=JUDGE_TEMPERATURE,
        max_tokens=JUDGE_MAX_TOKENS,
    )


def evaluate_explainer(
    cases: Sequence[ExplainerCase],
    *,
    llm: StructuredLLM | None = None,
    model: str = "fake-explainer",
    llm_judge: bool = False,
    judge_llm: StructuredLLM | None = None,
    judge_model: str = "fake-judge",
) -> ExplainerMetrics:
    """Evaluate the explainer across ``cases`` using programmatic checks (+ optional LLM judge).

    When ``llm`` is ``None``, runs in deterministic ``--fake`` mode using each case's
    ``fake_explanation`` stub. ``llm_judge`` is off by default.
    """
    check_names = (
        "mentions_correct_answer",
        "references_evidence",
        "no_contradiction",
        "within_length_limits",
        "no_wrong_answer_named",
    )
    check_passed: dict[str, int] = dict.fromkeys(check_names, 0)
    passed = 0
    failures: list[ExplainerCaseFailure] = []
    judge_scores: list[float] = []
    judge_passes = 0
    prompt_version = "explain.v2"

    active_judge: StructuredLLM | None = None
    if llm_judge:
        active_judge = judge_llm if judge_llm is not None else make_fake_judge_client()

    for case in cases:
        prompt_version, system, user = render_explain_prompt(case)
        case_llm: StructuredLLM = llm if llm is not None else make_fake_explainer_client(case)
        explanation = case_llm.generate_structured(
            Explanation,
            system,
            user,
            model=model,
            temperature=EXPLAINER_TEMPERATURE,
            max_tokens=EXPLAINER_MAX_TOKENS,
        )
        outcome = score_explanation(explanation, case)
        if outcome.mentions_correct_answer:
            check_passed["mentions_correct_answer"] += 1
        if outcome.references_evidence:
            check_passed["references_evidence"] += 1
        if outcome.no_contradiction:
            check_passed["no_contradiction"] += 1
        if outcome.within_length_limits:
            check_passed["within_length_limits"] += 1
        if outcome.no_wrong_answer_named:
            check_passed["no_wrong_answer_named"] += 1

        failed_checks = outcome.failed_names()
        detail_parts = list(outcome.details)

        if active_judge is not None:
            verdict = _judge_explanation(active_judge, case, explanation, model=judge_model)
            judge_scores.append(verdict.score)
            verdict_ok = verdict.faithful and verdict.helpful and verdict.score >= JUDGE_PASS_SCORE
            if verdict_ok:
                judge_passes += 1
            else:
                failed_checks.append("llm_judge")
                detail_parts.append(
                    f"LLM judge failed (score={verdict.score:.2f}): {verdict.reason}"
                )

        if not failed_checks:
            passed += 1
        else:
            failures.append(
                ExplainerCaseFailure(
                    case_id=case.id,
                    question_type=case.question_type,
                    reason_code=case.reason_code,
                    lang=case.lang,
                    failed_checks=failed_checks,
                    detail="; ".join(detail_parts),
                )
            )

    total = len(cases)
    return ExplainerMetrics(
        total=total,
        passed=passed,
        failed=total - passed,
        pass_rate=_rate(passed, total),
        check_pass_rates={name: _rate(count, total) for name, count in check_passed.items()},
        prompt_version=prompt_version,
        llm_judge_enabled=llm_judge,
        llm_judge_avg_score=round(sum(judge_scores) / len(judge_scores), 4)
        if judge_scores
        else None,
        llm_judge_pass_rate=_rate(judge_passes, len(judge_scores)) if judge_scores else None,
        failures=failures,
    )


def _mmss(seconds: float) -> str:
    minutes, rest = divmod(int(max(0.0, seconds)), 60)
    return f"{minutes:02d}:{rest:02d}"


def _time_range(start_s: float, end_s: float) -> str:
    return f"{_mmss(start_s)}-{_mmss(end_s)}"


def _rate(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0
