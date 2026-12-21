"""Validator: pipeline node 10 (MASTER_CONTEXT §9, L-16).

A blind solver LLM answers the section's questions from the transcript and the
learner's view of each group (``QuestionGroup.to_public()``: no keys, accepted answers,
evidence or notes). The real grader marks its answers against the keys. Code rules
(``validation/rules.py``) add the other reject reasons. Every question gets a
``ValidationReport`` in its ``questions.validation`` entry; a group's questions become
``validated`` only when all of them pass. The section result goes to ``state.validation``
with feedback lines for the next question-generation attempt and the reject rate per
reason.

Map, plan and diagram labelling are not sent to the solver: their image is drawn later
from the key (qgen_labelling.v1.md), so their letters cannot be worked out from the
transcript. The code rules still apply to them.
"""

import json
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from string import Template
from typing import Any, Protocol, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from validation.rules import (
    Finding,
    RejectCode,
    RejectReason,
    ambiguous,
    check_group,
    option_balance,
    solver_mismatch,
)

from listening_core.config import LLMSettings
from listening_core.grading import grade_attempt
from listening_core.llm.client import StructuredLLM
from listening_core.schemas.answers import TEXT_ANSWER_MAX_CHARS, ChoiceAnswer, TextAnswer
from listening_core.schemas.question_bank import (
    LABELLING_TYPES,
    TEMPLATE_PLACEHOLDER,
    Question,
    QuestionGroup,
    QuestionType,
    is_text_answer,
)
from listening_core.schemas.transcript import Transcript
from listening_core.transcripts import full_text

logger = logging.getLogger(__name__)

_PROMPT_FILE = Path(__file__).resolve().parents[1] / "prompts" / "solver.v1.md"
TEMPERATURE = 0.0  # §10: validator
_MAX_TOKENS = 3000
_FRONT_MATTER = re.compile(r"\A---\s*\n(?P<header>.*?)\n---\s*\n(?P<body>.*)\Z", re.DOTALL)
_HEADER_FIELD = re.compile(r"(?m)^(name|version):\s*(\S+)\s*$")
_USER_MARKER = "<!-- user-prompt -->"
# "B", "b.", "(B)" or "B) It has a bigger garden." -- a letter, then punctuation or the end.
_LABELLED_KEY = re.compile(r"\(?([A-Za-z])\)?(?:[.):]\s.*|[.):]?)", re.DOTALL)
_SET_SEPARATORS = re.compile(r"\band\b|[\s,;/&.()]+", re.IGNORECASE)  # "B and D", "B, D"


class SolverOutputError(RuntimeError):
    """The solver did not return exactly one answer per question."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SolverAnswer(_Strict):
    """What the solver returns for one question."""

    number: int
    answer: str
    confidence: float = Field(ge=0, le=1)
    ambiguous: bool
    ambiguity_reason: str | None = None


class SolverAnswers(_Strict):
    """The structured output requested from the solver: one entry per question."""

    answers: list[SolverAnswer]


class ValidationReport(_Strict):
    """One question's result, stored in questions.validation (§5)."""

    passed: bool
    reasons: list[RejectReason]
    solver_answer: str | None  # None when the solver was not asked (labelling types)
    confidence: float | None


class ValidationMetrics(_Strict):
    questions: int
    rejected: int  # questions with at least one reason
    reject_rate: float
    by_reason: dict[RejectCode, int]  # questions with each reason
    reject_rate_by_reason: dict[RejectCode, float]


class SectionValidation(_Strict):
    """The section result, kept in ``GenerationState.validation`` (§9)."""

    passed: bool
    feedback: list[str]  # for generate_questions (L-14) on the next attempt
    metrics: ValidationMetrics
    prompt_version: dict[str, int]  # the solver prompt; empty if it was not asked


# ---------------------------------------------------------------- solver prompt


@dataclass(frozen=True)
class SolverPrompt:
    system: str
    user: str
    name: str
    version: int


def render_solver_prompt(groups: Sequence[QuestionGroup], transcript: Transcript) -> SolverPrompt:
    """Render the solver prompt from the learner's view of each group: never the keys."""
    name, version, system, user_template = _load_prompt()
    payload = [_public_payload(group) for group in groups]
    user = Template(user_template).substitute(
        questions=json.dumps(payload, ensure_ascii=False, indent=2),
        transcript=full_text(transcript),
    )
    return SolverPrompt(system.strip(), user.strip(), name, version)


def _public_payload(group: QuestionGroup) -> dict[str, Any]:
    public = group.to_public()
    numbers = {str(q.id): q.number for q in public.questions}
    template = public.template
    if template:
        template = TEMPLATE_PLACEHOLDER.sub(
            lambda m: f"[Q{numbers.get(m.group(1).strip(), '?')}]", template
        )
    return {
        "type": public.type.value,
        "instructions": public.instructions,
        "word_limit": public.word_limit.model_dump() if public.word_limit else None,
        "options": [option.model_dump() for option in public.options or []],
        "allow_reuse": public.allow_reuse,
        "template": template,
        "questions": [{"number": q.number, "prompt": q.prompt} for q in public.questions],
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


def solver_model(settings: LLMSettings) -> str:
    """LLM_MODEL_VALIDATOR, or the generator model when no separate validator is set."""
    model = settings.model_validator or settings.model_generator
    if not model:
        raise ValueError("Set LLM_MODEL_VALIDATOR (or LLM_MODEL_GENERATOR) for the solver")
    return model


def solve(
    llm: StructuredLLM, groups: Sequence[QuestionGroup], transcript: Transcript, *, model: str
) -> dict[int, SolverAnswer]:
    """Ask the solver once for every question of ``groups``; key the answers by number."""
    if not groups:
        return {}
    prompt = render_solver_prompt(groups, transcript)
    result = llm.generate_structured(
        SolverAnswers,
        prompt.system,
        prompt.user,
        model=model,
        temperature=TEMPERATURE,
        max_tokens=_MAX_TOKENS,
    )
    got = sorted(answer.number for answer in result.answers)
    expected = sorted(q.number for group in groups for q in group.questions if q.number)
    if got != expected:
        raise SolverOutputError(f"Expected answers for questions {expected}, got {got}.")
    answers = {answer.number: answer for answer in result.answers}
    for group in groups:
        answers |= _split_letters(group, answers)
    return answers


def _split_letters(
    group: QuestionGroup, answers: Mapping[int, SolverAnswer]
) -> dict[int, SolverAnswer]:
    """Give each question of a "Choose TWO" group one letter when the solver wrote the whole
    set for each of them (``"BD"`` twice). The group is graded as a set, so order is free."""
    if group.type != QuestionType.MCQ_MULTI:
        return {}
    numbers = [question.number or 0 for question in group.questions]
    sets = {frozenset(_SET_SEPARATORS.sub("", answers[n].answer).upper()) for n in numbers}
    if len(sets) != 1:
        return {}
    letters = sorted(sets.pop())
    if len(letters) != len(numbers) or set(letters) - {o.key for o in group.options or []}:
        return {}
    return {
        number: answers[number].model_copy(update={"answer": letter})
        for number, letter in zip(numbers, letters, strict=True)
    }


# ---------------------------------------------------------------- validation


class KeyedGroupLike(Protocol):
    """``KeyedGroup`` from extract_keys_evidence.py (L-15), read structurally because
    pipeline nodes cannot import each other."""

    @property
    def group(self) -> QuestionGroup: ...

    @property
    def validation(self) -> Mapping[UUID, Mapping[str, Any]]: ...

    @property
    def prompt_versions(self) -> Mapping[str, int]: ...

    def model_copy(
        self, *, update: Mapping[str, Any] | None = None, deep: bool = False
    ) -> Self: ...


def validate_section[KeyedT: KeyedGroupLike](
    llm: StructuredLLM, keyed_groups: Sequence[KeyedT], transcript: Transcript, *, model: str
) -> tuple[list[KeyedT], SectionValidation]:
    """Validate every question of one section and return the updated groups and result."""
    groups = [keyed.group for keyed in keyed_groups]
    if not any(group.questions for group in groups):
        raise ValueError("validate_solver needs at least one question")
    _require_numbers(groups)
    solvable = [g for g in groups if g.type not in LABELLING_TYPES]
    answers = solve(llm, solvable, transcript, model=model)

    source = "\n".join(segment.text for segment in transcript.segments)
    findings: list[Finding] = option_balance(groups)
    for keyed in keyed_groups:
        findings += check_group(keyed.group, keyed.validation, source)
        if keyed.group.type not in LABELLING_TYPES:
            findings += _solver_findings(keyed.group, answers)

    reasons: dict[UUID, list[RejectReason]] = {q.id: [] for g in groups for q in g.questions}
    for finding in findings:
        for question_id in finding.question_ids:
            reasons[question_id].append(finding.reason)

    name, version, _, _ = _load_prompt()
    solver_version = {name: version} if solvable else {}
    updated = [_apply(keyed, reasons, answers, solver_version) for keyed in keyed_groups]
    metrics = reject_metrics(reasons)
    _log(metrics)
    result = SectionValidation(
        passed=metrics.rejected == 0,
        feedback=feedback_lines(groups, findings),
        metrics=metrics,
        prompt_version=solver_version,
    )
    return updated, result


def _require_numbers(groups: Sequence[QuestionGroup]) -> None:
    if any(q.number is None for g in groups for q in g.questions):
        raise ValueError(
            "validate_solver needs numbered questions (numbered by generate_questions)"
        )


def _solver_findings(group: QuestionGroup, answers: Mapping[int, SolverAnswer]) -> list[Finding]:
    responses: dict[UUID, TextAnswer | ChoiceAnswer | None] = {}
    for question in group.questions:
        text = answers[question.number or 0].answer.strip()
        if is_text_answer(group.type):
            responses[question.id] = TextAnswer(text=text[:TEXT_ANSWER_MAX_CHARS])
        else:
            responses[question.id] = ChoiceAnswer(choice=choice_key(text))
    grades = grade_attempt([group], responses)
    findings = []
    for question, grade in zip(group.questions, grades, strict=True):
        answer = answers[question.number or 0]
        for finding in (
            solver_mismatch(question, grade, answer.answer),
            ambiguous(question, answer.ambiguous, answer.ambiguity_reason),
        ):
            if finding is not None:
                findings.append(finding)
    return findings


def choice_key(answer: str) -> str:
    """The option key of a choice answer: ``"B) It has a garden."`` gives ``"B"``.

    Anything else is returned unchanged for the grader to reject, so ``"A bigger garden"``
    never counts as option A.
    """
    text = answer.strip()
    match = _LABELLED_KEY.fullmatch(text)
    return match.group(1).upper() if match else text


def _apply[KeyedT: KeyedGroupLike](
    keyed: KeyedT,
    reasons: Mapping[UUID, list[RejectReason]],
    answers: Mapping[int, SolverAnswer],
    prompt_version: Mapping[str, int],
) -> KeyedT:
    group_passed = all(not reasons[q.id] for q in keyed.group.questions)
    status = "validated" if group_passed else "draft"
    validation = {qid: dict(entry) for qid, entry in keyed.validation.items()}
    questions = []
    for question in keyed.group.questions:
        solved = None if keyed.group.type in LABELLING_TYPES else answers[question.number or 0]
        report = ValidationReport(
            passed=not reasons[question.id],
            reasons=reasons[question.id],
            solver_answer=solved.answer if solved else None,
            confidence=solved.confidence if solved else None,
        )
        validation[question.id] = {
            **validation.get(question.id, {}),
            **report.model_dump(mode="json"),
        }
        questions.append(question.model_copy(update={"status": status}))
    group = keyed.group.model_copy(update={"questions": questions})
    return keyed.model_copy(
        update={
            "group": group,
            "validation": validation,
            "prompt_versions": (
                dict(keyed.prompt_versions)
                if keyed.group.type in LABELLING_TYPES
                else {**keyed.prompt_versions, **prompt_version}
            ),
        }
    )


# ---------------------------------------------------------------- feedback and metrics


def feedback_lines(groups: Sequence[QuestionGroup], findings: Sequence[Finding]) -> list[str]:
    """One line per finding, in question order, for the question writer's next attempt."""
    by_id = {q.id: (q, g) for g in groups for q in g.questions}

    def first_number(finding: Finding) -> int:
        return min(by_id[qid][0].number or 0 for qid in finding.question_ids)

    lines = []
    for finding in sorted(findings, key=first_number):
        questions = [by_id[qid][0] for qid in finding.question_ids]
        lines.append(f"{_label(questions)}: {finding.reason.code.value}: {finding.reason.detail}")
    return lines


def _label(questions: Sequence[Question]) -> str:
    numbers = ", ".join(str(q.number) for q in questions)
    if len(questions) > 1:
        return f"Questions {numbers} ({questions[0].type.value})"
    question = questions[0]
    text = next((v for v in question.prompt.values() if isinstance(v, str) and v.strip()), "")
    shown = f", {text.strip()!r}" if text else ""
    return f"Question {numbers} ({question.type.value}{shown})"


def reject_metrics(reasons: Mapping[UUID, Sequence[RejectReason]]) -> ValidationMetrics:
    """Reject rate overall and per reason, as shares of the section's questions."""
    total = len(reasons)
    by_reason = {
        code: sum(1 for found in reasons.values() if any(r.code == code for r in found))
        for code in RejectCode
    }
    rejected = sum(1 for found in reasons.values() if found)
    return ValidationMetrics(
        questions=total,
        rejected=rejected,
        reject_rate=_rate(rejected, total),
        by_reason=by_reason,
        reject_rate_by_reason={code: _rate(count, total) for code, count in by_reason.items()},
    )


def _rate(count: int, total: int) -> float:
    return round(count / total, 4) if total else 0.0


def _log(metrics: ValidationMetrics) -> None:
    per_reason = ", ".join(
        f"{code.value}={rate:.0%}" for code, rate in metrics.reject_rate_by_reason.items() if rate
    )
    logger.info(
        "validate_solver: %d of %d questions rejected (%.0f%%)%s",
        metrics.rejected,
        metrics.questions,
        100 * metrics.reject_rate,
        f": {per_reason}" if per_reason else "",
        extra={"validation_metrics": metrics.model_dump(mode="json")},
    )


# ---------------------------------------------------------------- pipeline node


class ValidationState(Protocol):
    """The ``GenerationState`` fields (§9) this node reads and writes."""

    @property
    def transcript(self) -> Transcript | None: ...

    @property
    def groups(self) -> Sequence[KeyedGroupLike]: ...

    def model_copy(
        self, *, update: Mapping[str, Any] | None = None, deep: bool = False
    ) -> Self: ...


def validate_solver[StateT: ValidationState](
    state: StateT, *, llm: StructuredLLM, model: str
) -> StateT:
    """Validate ``state.groups``; put the section result in ``state.validation``.

    Bind ``llm`` and ``model`` (``solver_model(settings)``) with ``functools.partial`` in
    the graph. The graph routes on ``state.validation.passed`` (retries belong to L-17).
    """
    if state.transcript is None:
        raise ValueError("validate_solver needs state.transcript")
    groups, result = validate_section(llm, state.groups, state.transcript, model=model)
    return state.model_copy(update={"groups": groups, "validation": result})
