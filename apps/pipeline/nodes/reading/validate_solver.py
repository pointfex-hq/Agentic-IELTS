"""Blind solvers for one Reading section (§R8 step 7, R-22).

Two solver runs answer the questions from the passage and the learner's view of each group
(``QuestionGroup.to_public()``: no keys, accepted answers, evidence or notes). The real grader
marks both answer sets. A group is ``validated`` only when both runs agree with every key,
nobody flags an ambiguity and the rules of R-20 and R-21 found nothing.

Result: ``Question.status``, a ``ValidationReport`` per question in ``KeyedGroup.validation``
(for ``questions.validation``, §5) and the section result with feedback in ``state.validation``.
The graph owns the retry limit and ``needs_human``.
"""

import json
import logging
import re
from collections.abc import Mapping, Sequence
from enum import StrEnum
from pathlib import Path
from string import Template
from typing import TYPE_CHECKING
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from reading_models import PassageDraft, ReadingGenerationState, SolverValidation
from validation.reading_rules import describe_items

from listening_core.config import load_llm_settings
from listening_core.grading import grade_attempt
from listening_core.llm.client import StructuredLLM
from listening_core.llm.fake import FakeLLMClient
from listening_core.schemas.answers import ChoiceAnswer, TextAnswer
from listening_core.schemas.question_bank import Question, QuestionGroup, QuestionType
from listening_core.schemas.reading import Passage

from .extract_keys_evidence import KeyedGroup

if TYPE_CHECKING:
    from validate_solver import _SET_SEPARATORS, SolverOutputError, _public_payload
    from write_script import _strip_front_matter
else:
    from nodes.validate_solver import _SET_SEPARATORS, SolverOutputError, _public_payload
    from nodes.write_script import _strip_front_matter

logger = logging.getLogger(__name__)

PROMPTS = Path(__file__).resolve().parents[2] / "prompts" / "reading"
SOLVER, SKEPTIC = "solver", "solver_skeptic"
TEMPERATURE = 0.0  # §R9: solvers
MAX_TOKENS = 4000
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
# "iv", "iv.", "(B)" or "B) It is cheaper." -- a key, then punctuation or the end.
_LABELLED_KEY = re.compile(r"\(?(\w+)\)?(?:[.):]\s.*|[.):]?)", re.DOTALL)
_NOT_GIVEN_MIX_UPS = ({"FALSE", "NOT_GIVEN"}, {"NO", "NOT_GIVEN"})


class RejectReason(StrEnum):
    """Why a question is rejected, the most dangerous reason first."""

    TFNG_DISAGREEMENT = "tfng_disagreement"
    SOLVER_MISMATCH = "solver_mismatch"
    AMBIGUOUS = "ambiguous"
    RULE_VIOLATION = "rule_violation"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SolverAnswer(_Strict):
    """One answer in the learner payload shape."""

    number: int
    answer: TextAnswer | ChoiceAnswer
    reason: str
    ambiguous: bool


class SolverAnswers(_Strict):
    """The structured output requested from each solver: one entry per question."""

    answers: list[SolverAnswer]


class Finding(_Strict):
    code: RejectReason
    detail: str


class ValidationReport(_Strict):
    """One question's result. ``passed`` and ``reasons`` have the same shape as in Listening:
    the review tool and the approve endpoint read them."""

    passed: bool  # False when this question has a finding of its own
    reject_reason: RejectReason | None  # the first of ``reasons``
    reasons: list[Finding]
    solver_answers: dict[str, SolverAnswer]  # by prompt name


type Findings = dict[UUID, list[Finding]]


# --------------------------------------------------------------------------- solving


def _solve(
    llm: StructuredLLM, name: str, groups: Sequence[QuestionGroup], passage: str, *, model: str
) -> tuple[dict[UUID, SolverAnswer], int]:
    """Ask one solver for every question. Returns the answers and the prompt version."""
    filename = f"{name}.v1.md"
    body, version = _strip_front_matter((PROMPTS / filename).read_text(encoding="utf-8"), filename)
    system, user = body.split("<!-- user-prompt -->")
    questions = json.dumps([_public_payload(g) for g in groups], ensure_ascii=False, indent=2)
    reply = llm.generate_structured(
        SolverAnswers,
        system.strip(),
        Template(user).substitute(questions=questions, passage=passage).strip(),
        model=model,
        temperature=TEMPERATURE,
        max_tokens=MAX_TOKENS,
    )
    ids = {q.number: q.id for group in groups for q in group.questions}
    got = sorted(answer.number for answer in reply.answers)
    if got != list(ids):
        raise SolverOutputError(f"{name}: expected answers for questions {list(ids)}, got {got}.")
    answers = {ids[answer.number]: answer for answer in reply.answers}
    for group in groups:
        answers |= _option_keys(group, answers)
    return answers, version


def _numbered(groups: Sequence[QuestionGroup]) -> list[QuestionGroup]:
    """Copies that use section positions as numbers: questions have none before assembly."""
    numbered = []
    position = 0
    for group in groups:
        questions = []
        for question in group.questions:
            position += 1
            questions.append(question.model_copy(update={"number": position}))
        numbered.append(group.model_copy(update={"questions": questions}))
    return numbered


def _option_keys(
    group: QuestionGroup, answers: Mapping[UUID, SolverAnswer]
) -> dict[UUID, SolverAnswer]:
    """Choices as the group spells its keys. This changes notation only: the grader decides."""
    choices = {
        q.id: answer.choice
        for q in group.questions
        if isinstance(answer := answers[q.id].answer, ChoiceAnswer)
    }
    keys = [option.key for option in group.options or []]
    if group.type == QuestionType.MCQ_MULTI and len(choices) == len(group.questions):
        # "B and D" for every slot of a "Choose TWO" group means one letter for each slot.
        sets = {frozenset(_SET_SEPARATORS.sub("", c).upper()) for c in choices.values()}
        letters = sorted(next(iter(sets)))
        if len(sets) == 1 and len(letters) == len(choices) and set(letters) <= set(keys):
            choices = dict(zip(choices, letters, strict=True))
    return {
        qid: answers[qid].model_copy(update={"answer": ChoiceAnswer(choice=_key(choice, keys))})
        for qid, choice in choices.items()
    }


def _key(choice: str, keys: Sequence[str]) -> str:
    """``"Not given"`` is ``NOT_GIVEN`` and ``"iv."`` is ``iv``. Other text is left alone."""
    text = choice.strip()
    label = _LABELLED_KEY.fullmatch(text)
    for candidate in (text, label.group(1) if label else text):
        wanted = "_".join(candidate.casefold().split())
        for key in keys:
            if key.casefold() == wanted:
                return key
    return text


# --------------------------------------------------------------------------- findings


def _solver_findings(
    name: str, groups: Sequence[QuestionGroup], answers: Mapping[UUID, SolverAnswer]
) -> Findings:
    grades = {
        grade.question_id: grade
        for grade in grade_attempt(groups, {qid: a.answer for qid, a in answers.items()})
    }
    found: Findings = {}
    for group in groups:
        for question in group.questions:
            solved, grade = answers[question.id], grades[question.id]
            why = " ".join(solved.reason.split()) or "no reason given"
            findings = []
            if not grade.is_correct:
                answer = solved.answer
                shown = answer.text if isinstance(answer, TextAnswer) else answer.choice
                # The slots of a "Choose TWO" group are marked as one set.
                slots = group.questions if group.type == QuestionType.MCQ_MULTI else [question]
                key = " / ".join(k for slot in slots for k in slot.correct_keys())
                mixed_up = {shown, key} in _NOT_GIVEN_MIX_UPS
                code = RejectReason.TFNG_DISAGREEMENT if mixed_up else RejectReason.SOLVER_MISMATCH
                detail = (
                    f"{name} answered {shown!r} ({grade.reason_code.value}), "
                    f"but the key is {key!r}: {why}"
                )
                findings.append(Finding(code=code, detail=detail))
            if solved.ambiguous:
                detail = f"{name} found it ambiguous: {why}"
                findings.append(Finding(code=RejectReason.AMBIGUOUS, detail=detail))
            found[question.id] = findings
    return found


def _rule_lines(
    groups: Sequence[KeyedGroup], checked: SolverValidation, names: Mapping[UUID, str]
) -> list[str]:
    """The violations of R-21, then the questions that R-20 flagged.

    A flag rejects its question even if R-21 found the quote: ``evidence_not_found`` can hide
    other errors of the same entry, and the admin API never approves a flagged question.
    """
    lines = [] if checked.passed else list(checked.feedback)
    for group in groups:
        for question in group.questions:
            entry = group.validation.get(question.id, {})
            if error := entry.get("error"):
                message = entry.get("message", "flagged by extract_keys_evidence")
                lines.append(f"[{error}] {names[question.id]}: {message}")
    return lines


def _rule_findings(groups: Sequence[QuestionGroup], lines: Sequence[str]) -> Findings:
    """Give every line to the question or group it names, or to the section if it names none."""
    found: Findings = {q.id: [] for group in groups for q in group.questions}
    owners = {str(qid): [qid] for qid in found}
    owners |= {str(group.id): [q.id for q in group.questions] for group in groups}
    for line in lines:
        named = next((text for text in _UUID.findall(line) if text in owners), None)
        for qid in owners[named] if named else found:
            found[qid].append(Finding(code=RejectReason.RULE_VIOLATION, detail=line))
    return found


def _feedback(
    findings: Findings, names: Mapping[UUID, str], rule_lines: Sequence[str]
) -> list[str]:
    """One line per question and solver reason, then the rule lines as they are."""
    lines = []
    for code in RejectReason:
        if code == RejectReason.RULE_VIOLATION:
            continue
        for qid, found in findings.items():
            if details := [f.detail for f in found if f.code == code]:
                lines.append(f"[{code.value}] {names[qid]}: {'; '.join(details)}")
    return [*lines, *rule_lines]


# --------------------------------------------------------------------------- pipeline node


def _apply(
    group: KeyedGroup,
    findings: Findings,
    solved: Mapping[str, Mapping[UUID, SolverAnswer]],
    versions: Mapping[str, int],
) -> KeyedGroup:
    rejected = any(findings[q.id] for q in group.questions)
    validation = dict(group.validation)
    questions: list[Question] = []
    for question in group.questions:
        reasons = findings[question.id]
        report = ValidationReport(
            passed=not reasons,
            reject_reason=reasons[0].code if reasons else None,
            reasons=reasons,
            solver_answers={name: answers[question.id] for name, answers in solved.items()},
        )
        validation[question.id] = {
            **validation.get(question.id, {}),
            # The number is the section position in this run, not the final question number.
            **report.model_dump(mode="json", exclude={"solver_answers": {"__all__": {"number"}}}),
        }
        status = "rejected" if rejected else "validated"
        questions.append(question.model_copy(update={"status": status}))
    return group.model_copy(
        update={
            "questions": questions,
            "validation": validation,
            "prompt_versions": {**group.prompt_versions, **versions},
        }
    )


def _passage_text(state: ReadingGenerationState, passage: PassageDraft) -> str:
    """What the learner reads. The fact sheet stays out: it lists the planned absent facts."""
    title = passage.title if isinstance(passage, Passage) else state.topic
    texts = [text.model_dump() for text in passage.texts]
    return json.dumps({"title": title, "texts": texts}, ensure_ascii=False)


def validate_solver(state: ReadingGenerationState, *, llm: StructuredLLM) -> ReadingGenerationState:
    """Accept or reject every group and leave feedback for ``generate_questions``."""
    if not state.groups and isinstance(llm, FakeLLMClient):  # fake runs without a plan (R-14)
        return state.model_copy(update={"validation": SolverValidation(passed=True)})
    checked = state.validation
    if state.passage is None or not state.groups or checked is None:
        raise ValueError("validate_solver requires a passage, groups and verified evidence")
    groups = [
        group if isinstance(group, KeyedGroup) else KeyedGroup(**dict(group))
        for group in state.groups
        if isinstance(group, QuestionGroup)
    ]
    if len(groups) != len(state.groups):
        # Without keys there is nothing to grade. verify_evidence has named these questions.
        failed = SolverValidation(passed=False, feedback=checked.feedback)
        return state.model_copy(update={"validation": failed})

    settings = load_llm_settings()
    model = settings.model_validator or settings.model_generator  # as in Listening
    models = {SOLVER: model, SKEPTIC: settings.model_validator_alt or model}
    names = describe_items(groups)
    numbered = _numbered(groups)
    passage = _passage_text(state, state.passage)
    rule_lines = _rule_lines(groups, checked, names)
    findings = _rule_findings(groups, rule_lines)
    solved: dict[str, dict[UUID, SolverAnswer]] = {}
    versions: dict[str, int] = {}
    for name, solver_model in models.items():
        solved[name], versions[name] = _solve(llm, name, numbered, passage, model=solver_model)
        for qid, found in _solver_findings(name, numbered, solved[name]).items():
            findings[qid] += found
    order = list(RejectReason)
    for found in findings.values():
        found.sort(key=lambda finding: order.index(finding.code))

    result = SolverValidation(
        passed=checked.passed and not any(findings.values()),
        feedback=_feedback(findings, names, rule_lines),
    )
    logger.info(
        "validate_solver: %d of %d Reading questions rejected",
        sum(bool(found) for found in findings.values()),
        len(findings),
    )
    updated = [_apply(group, findings, solved, versions) for group in groups]
    return state.model_copy(update={"groups": updated, "validation": result})
