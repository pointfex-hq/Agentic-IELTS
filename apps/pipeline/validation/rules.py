"""Reject rules for the validator (MASTER_CONTEXT §9 node 10, L-16). Pure code: no I/O, no LLM.

Each rule returns ``Finding``s: the questions it rejects and one coded reason. Answers are
compared only with the real grader (``listening_core.grading``), never with new matching.
"""

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Any, NamedTuple
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from listening_core.grading.text_match import match_text
from listening_core.schemas.grading import GradeResult, ReasonCode
from listening_core.schemas.question_bank import (
    LABELLING_TYPES,
    TEMPLATE_PLACEHOLDER,
    Question,
    QuestionGroup,
    QuestionType,
    WordLimit,
    is_text_answer,
)

COPY_LIMIT_WORDS = 8  # R-GEN-03
# option_balance: R-GEN-18 allows at most 40% per letter over a whole test. One section has
# only a few single-answer MCQs, where 40% is often missed by chance, so the validator
# rejects only a heavy skew: one letter is the key of 3 or more and of over 60% of them.
OPTION_BALANCE_MIN_COUNT = 3
OPTION_BALANCE_MAX_SHARE = 0.6
EVIDENCE_NOT_FOUND = "evidence_not_found"  # the flag L-15 sets in questions.validation

_WORD = re.compile(r"[^\W_]+")
_DROP_APOSTROPHES = str.maketrans("", "", "'`" + "".join(map(chr, (0x2018, 0x2019, 0x02BC))))


class RejectCode(StrEnum):
    SOLVER_MISMATCH = "solver_mismatch"
    AMBIGUOUS = "ambiguous"
    EVIDENCE_NOT_FOUND = "evidence_not_found"
    ANSWER_VIOLATES_WORD_LIMIT = "answer_violates_word_limit"
    COPIES_TRANSCRIPT = "copies_transcript"
    DUPLICATE_ANSWER_IN_GROUP = "duplicate_answer_in_group"
    OPTION_BALANCE = "option_balance"


class RejectReason(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: RejectCode
    detail: str


class Finding(NamedTuple):
    """One reject reason and the questions it applies to (more than one for group rules)."""

    question_ids: tuple[UUID, ...]
    reason: RejectReason


def _finding(questions: Sequence[Question], code: RejectCode, detail: str) -> Finding:
    return Finding(tuple(q.id for q in questions), RejectReason(code=code, detail=detail))


# ---------------------------------------------------------------- solver rules


def solver_mismatch(question: Question, grade: GradeResult, solver_answer: str) -> Finding | None:
    """The blind solver's answer, marked by the real grader, is not correct (R-GEN-06)."""
    if grade.is_correct:
        return None
    key = question.correct_answer
    shown = key if isinstance(key, str) else " / ".join(key)
    answered = (
        "gave no answer"
        if grade.reason_code == ReasonCode.BLANK
        else f"answered {solver_answer.strip()!r} (graded {grade.reason_code.value})"
    )
    return _finding(
        [question],
        RejectCode.SOLVER_MISMATCH,
        f"a solver who never saw the key {answered}, but the key is {shown!r}. "
        "Make the audio lead to exactly one answer (R-GEN-06).",
    )


def ambiguous(question: Question, is_ambiguous: bool, reason: str | None) -> Finding | None:
    """The solver says more than one answer fits, or none is settled (R-GEN-06, R-GEN-11)."""
    if not is_ambiguous:
        return None
    why = (reason or "").strip() or "no reason given"
    return _finding(
        [question],
        RejectCode.AMBIGUOUS,
        f"the solver found it ambiguous: {why}. Rule out every other answer in the audio "
        "(R-GEN-06, R-GEN-11).",
    )


# ---------------------------------------------------------------- key and wording rules


def evidence_not_found(question: Question, entry: Mapping[str, Any]) -> Finding | None:
    """Evidence extraction (L-15) could not find the quote in the transcript."""
    if entry.get("error") != EVIDENCE_NOT_FOUND:
        return None
    return _finding(
        [question],
        RejectCode.EVIDENCE_NOT_FOUND,
        f"its evidence quote is not in the transcript: {question.evidence.quote!r}. The "
        "answer must be stated in the audio (R-GEN-02, R-GEN-16).",
    )


def answer_violates_word_limit(question: Question, group: QuestionGroup) -> Finding | None:
    """A text key longer than the group's word limit, counted by the grader (R-GEN-09)."""
    if not is_text_answer(group.type) or not isinstance(question.correct_answer, str):
        return None
    key = question.correct_answer
    result = match_text(key, [key], group.word_limit, question_id=question.id)
    if result.reason_code != ReasonCode.EXCEEDS_WORD_LIMIT:
        return None
    return _finding(
        [question],
        RejectCode.ANSWER_VIOLATES_WORD_LIMIT,
        f"the key {key!r} breaks the word limit ({_describe_limit(group.word_limit)}) (R-GEN-09).",
    )


def copies_transcript(group: QuestionGroup, source: str) -> list[Finding]:
    """Question text, options or template copying 8+ consecutive transcript words (R-GEN-03).

    A copied prompt rejects its question; copied options or template text reject the group.
    """
    findings = []
    for question in group.questions:
        texts = [value for value in question.prompt.values() if isinstance(value, str)]
        findings += [
            _copy_finding([question], run) for text in texts for run in copied_ngrams(text, source)
        ]
    shared = [option.text for option in group.options or []]
    if group.template:
        shared += TEMPLATE_PLACEHOLDER.split(group.template)[::2]
    findings += [
        _copy_finding(group.questions, run)
        for text in shared
        for run in copied_ngrams(text, source)
    ]
    return findings


def _copy_finding(questions: Sequence[Question], run: str) -> Finding:
    return _finding(
        questions,
        RejectCode.COPIES_TRANSCRIPT,
        f"copies {COPY_LIMIT_WORDS}+ words from the transcript: {run!r}. Paraphrase the "
        "audio instead (R-GEN-03).",
    )


def duplicate_answers(group: QuestionGroup) -> list[Finding]:
    """Two questions of one group with the same answer.

    Text answers are compared with the grader: two questions are duplicates when one key
    would be marked correct for the other question. Letters may repeat only in matching
    groups with ``allow_reuse`` and across different single-answer MCQs.
    """
    if is_text_answer(group.type):
        same = _same_text_answer
    elif (
        group.type in LABELLING_TYPES
        or group.type == QuestionType.MCQ_MULTI
        or (group.type == QuestionType.MATCHING and not group.allow_reuse)
    ):
        same = _same_choice
    else:
        return []
    clusters: list[list[Question]] = []
    for question in group.questions:
        cluster = next((c for c in clusters if same(c[0], question, group)), None)
        if cluster is None:
            clusters.append([question])
        else:
            cluster.append(question)
    findings = []
    for cluster in clusters:
        if len(cluster) > 1:
            numbers = _numbers(cluster)
            key = cluster[0].correct_answer
            findings.append(
                _finding(
                    cluster,
                    RejectCode.DUPLICATE_ANSWER_IN_GROUP,
                    f"questions {numbers} have the same answer {key!r}. Each question in a "
                    "group needs its own answer (R-GEN-05, R-GEN-06).",
                )
            )
    return findings


def _same_text_answer(first: Question, second: Question, group: QuestionGroup) -> bool:
    def accepts(question: Question, other: Question) -> bool:
        if not isinstance(other.correct_answer, str):
            return False
        result = match_text(
            other.correct_answer,
            question.accepted_answers,
            group.word_limit,
            question_id=question.id,
        )
        return result.is_correct

    return accepts(first, second) or accepts(second, first)


def _same_choice(first: Question, second: Question, group: QuestionGroup) -> bool:
    return {k.upper() for k in first.correct_keys()} & {
        k.upper() for k in second.correct_keys()
    } != set()


# ---------------------------------------------------------------- section rules


def option_balance(groups: Sequence[QuestionGroup]) -> list[Finding]:
    """Single-answer MCQ keys of one section heavily skewed to one letter (R-GEN-18)."""
    questions = [q for g in groups if g.type == QuestionType.MCQ_SINGLE for q in g.questions]
    keys = [q.correct_keys()[0].upper() for q in questions if q.correct_keys()]
    if not keys:
        return []
    letter, count = Counter(keys).most_common(1)[0]
    if count < OPTION_BALANCE_MIN_COUNT or count / len(keys) <= OPTION_BALANCE_MAX_SHARE:
        return []
    skewed = [q for q in questions if q.correct_keys() and q.correct_keys()[0].upper() == letter]
    percent = math.floor(100 * count / len(keys))
    return [
        _finding(
            skewed,
            RejectCode.OPTION_BALANCE,
            f"the key is {letter} for {count} of the section's {len(keys)} single-answer "
            f"MCQ questions ({percent}%). Spread the correct letters (R-GEN-18, R-GEN-124).",
        )
    ]


def check_group(
    group: QuestionGroup, entries: Mapping[UUID, Mapping[str, Any]], source: str
) -> list[Finding]:
    """Every rule that needs neither the solver nor the other groups."""
    findings: list[Finding] = []
    for question in group.questions:
        for finding in (
            evidence_not_found(question, entries.get(question.id, {})),
            answer_violates_word_limit(question, group),
        ):
            if finding is not None:
                findings.append(finding)
    return findings + copies_transcript(group, source) + duplicate_answers(group)


# ---------------------------------------------------------------- helpers


def copied_ngrams(text: str, source: str, n: int = COPY_LIMIT_WORDS) -> list[str]:
    """Return each run of ``n`` or more consecutive words of ``text`` that ``source`` contains.

    Same as ``copied_ngrams`` in nodes/generate_questions.py (L-14), which pipeline code
    cannot import; tests check that the two agree.
    """
    if n < 1:
        raise ValueError("n must be at least 1")
    words = _words(text)
    source_words = _words(source)
    source_ngrams = {tuple(source_words[i : i + n]) for i in range(len(source_words) - n + 1)}
    covered = [False] * len(words)
    for i in range(len(words) - n + 1):
        if tuple(words[i : i + n]) in source_ngrams:
            covered[i : i + n] = [True] * n
    runs: list[str] = []
    run: list[str] = []
    for word, is_copied in zip(words, covered, strict=True):
        if is_copied:
            run.append(word)
        elif run:
            runs.append(" ".join(run))
            run = []
    if run:
        runs.append(" ".join(run))
    return runs


def _words(text: str) -> list[str]:
    # Casefold can introduce combining sequences, so restore NFKC afterwards.
    folded = unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", text).casefold())
    return _WORD.findall(folded.translate(_DROP_APOSTROPHES))


def _describe_limit(word_limit: WordLimit | None) -> str:
    if word_limit is None:
        return "none"
    words = f"at most {word_limit.max_words} word{'s' if word_limit.max_words > 1 else ''}"
    return f"{words} and/or a number" if word_limit.allow_number else words


def _numbers(questions: Sequence[Question]) -> str:
    return ", ".join(str(q.number) if q.number is not None else "?" for q in questions)
