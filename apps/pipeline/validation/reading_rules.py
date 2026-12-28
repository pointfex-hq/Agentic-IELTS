"""Independent, deterministic checks for Reading content (Reading §R2, §R5 and §R8)."""

import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from string import ascii_uppercase
from uuid import UUID

from reading_models import DraftGroup, DraftQuestion

from listening_core.grading.normalize import normalize
from listening_core.grading.text_match import match_text
from listening_core.reading.passage_rules import word_count, word_range
from listening_core.reading.quotes import find_quote, normalize_for_match
from listening_core.schemas.grading import ReasonCode
from listening_core.schemas.question_bank import (
    MATCHING_TYPES,
    MIN_EXTRA_HEADINGS,
    NOT_GIVEN_OPTION_KEYS,
    TEMPLATE_PLACEHOLDER,
    Question,
    QuestionGroup,
    QuestionType,
    TextEvidence,
    is_text_answer,
)
from listening_core.schemas.reading import ExamType, PassageText, ReadingTestContent
from validation.rules import copied_ngrams

type Blueprint = Sequence[Mapping[str, object]]
_MCQ_SIZES = {QuestionType.MCQ_SINGLE: (3, 4), QuestionType.MCQ_MULTI: (5, 7)}
_SECTION_COUNTS = {1: 13, 2: 13, 3: 14}
# One word for a reader: "city's" and "well-known" are not split.
_WORD = re.compile(r"[^\W_]+(?:['-][^\W_]+)*")


def describe_items(groups: Sequence[DraftGroup | QuestionGroup]) -> dict[UUID, str]:
    """Name every group and question of a section so that the question writer can find it.

    The writer sees question types and section positions, never ids. A question that has its
    final number keeps it. The id stays in the text for code and logs.
    """
    found: dict[UUID, str] = {}
    position = 0
    for group in groups:
        questions: Sequence[DraftQuestion | Question] = group.questions
        numbers: list[int] = []
        for index, question in enumerate(questions, start=1):
            position += 1
            numbers.append(question.number or position)
            place = f"{group.type} {index} of {len(questions)}"
            found[question.id] = f"Q{numbers[-1]} ({place}, {question.id})"
        span = "-".join(f"Q{n}" for n in sorted({numbers[0], numbers[-1]})) if numbers else "empty"
        found[group.id] = f"group {span} ({group.type}, {group.id})"
    return found


@dataclass(frozen=True)
class Section:
    """Inputs for one validation pass, before or after final question numbering."""

    exam_type: ExamType
    section_no: int
    texts: Sequence[PassageText]
    groups: Sequence[QuestionGroup]
    blueprint: Blueprint = ()
    reasked: frozenset[UUID] = frozenset()

    @property
    def paragraphs(self) -> dict[str, str]:
        return {p.label: p.text for text in self.texts for p in text.paragraphs}

    @property
    def names(self) -> dict[UUID, str]:
        return describe_items(self.groups)

    @property
    def spans(self) -> dict[UUID, tuple[int, int]]:
        """Resolve current evidence. A failed lookup has no guessed position."""
        paragraphs = self.paragraphs
        found: dict[UUID, tuple[int, int]] = {}
        for group in self.groups:
            for question in group.questions:
                evidence = question.evidence
                if isinstance(evidence, TextEvidence):
                    span = find_quote(paragraphs.get(evidence.paragraph, ""), evidence.quote)
                    if span is not None:
                        found[question.id] = span
        return found


def quote_in_paragraph(section: Section) -> list[str]:
    spans = section.spans
    names = section.names
    errors = []
    for group in section.groups:
        for q in group.questions:
            if q.id not in spans:
                label = q.evidence.paragraph if isinstance(q.evidence, TextEvidence) else "?"
                action = "flag after re-ask" if q.id in section.reasked else "re-ask once"
                errors.append(
                    f"[quote_in_paragraph] {names[q.id]}: "
                    f"quote missing in paragraph {label}, {action}"
                )
    return errors


def answer_in_passage(section: Section) -> list[str]:
    names = section.names
    errors = []
    source = [normalize_for_match(body) for body in section.paragraphs.values()]
    for group in section.groups:
        if not is_text_answer(group.type):
            continue
        for q in group.questions:
            quote = q.evidence.quote if isinstance(q.evidence, TextEvidence) else ""
            bodies = [normalize_for_match(quote), *source]
            for answer in q.accepted_answers:
                # Outer punctuation does not count, as in R-20 and the grader.
                key = normalize_for_match(normalize(answer))
                prefix = f"[answer_in_passage] {names[q.id]}: {answer!r}"
                if not key or not any(key in body for body in bodies):
                    errors.append(f"{prefix} missing from the quote and passage")
                grade = match_text(answer, [answer], group.word_limit, question_id=q.id)
                if grade.reason_code == ReasonCode.EXCEEDS_WORD_LIMIT:
                    errors.append(f"{prefix} exceeds the word limit")
    return errors


def tfng_mix(section: Section) -> list[str]:
    names = section.names
    errors = []
    for group in section.groups:
        keys = NOT_GIVEN_OPTION_KEYS.get(group.type)
        size = len(group.questions)
        if keys and size >= 6:
            counts = Counter(key for q in group.questions for key in q.correct_keys())
            if any(not 2 <= counts[key] <= size // 2 for key in keys):
                errors.append(f"[tfng_mix] {names[group.id]}: use each key 2 to {size // 2} times")
    return errors


def evidence_role(section: Section) -> list[str]:
    names = section.names
    errors = []
    for group in section.groups:
        for q in group.questions:
            if not isinstance(q.evidence, TextEvidence):
                continue  # quote_in_paragraph reports missing text evidence.
            expected = "supports"
            if group.type in NOT_GIVEN_OPTION_KEYS:
                keys = q.correct_keys()
                if len(keys) != 1 or keys[0] not in NOT_GIVEN_OPTION_KEYS[group.type]:
                    errors.append(
                        f"[evidence_role] {names[q.id]}: expected one valid statement key"
                    )
                    continue
                if keys[0] in ("FALSE", "NO"):
                    expected = "contradicts"
                elif keys[0] == "NOT_GIVEN":
                    expected = "anchor"
                    if not (q.distractor_note or "").strip():
                        errors.append(f"[evidence_role] {names[q.id]}: explain what is missing")
            if q.evidence.role != expected:
                errors.append(f"[evidence_role] {names[q.id]}: expected {expected} evidence")
    return errors


def group_order(section: Section) -> list[str]:
    spans = section.spans
    names = section.names
    errors = []
    for group in section.groups:
        if group.type in MATCHING_TYPES:
            continue
        previous: tuple[str, int] | None = None
        # Draft slots are unnumbered. Stable sorting retains their generation order.
        for q in sorted(group.questions, key=lambda q: q.number or 0):
            if not isinstance(q.evidence, TextEvidence) or q.id not in spans:
                continue
            position = (q.evidence.paragraph, spans[q.id][0])
            if previous is not None and position < previous:
                errors.append(f"[group_order] {names[q.id]}: evidence precedes the previous item")
            previous = position
    return errors


def no_verbatim_copy(section: Section) -> list[str]:
    names = section.names
    errors = []
    sources = [" ".join(p.text for p in text.paragraphs) for text in section.texts]
    for group in section.groups:
        written = [
            (names[group.id], group.instructions),
            *(
                (names[q.id], value)
                for q in group.questions
                for value in q.prompt.values()
                if isinstance(value, str)
            ),
            *((f"option {o.key} in {names[group.id]}", o.text) for o in group.options or []),
            *(
                (f"template of {names[group.id]}", part)
                for part in TEMPLATE_PLACEHOLDER.split(group.template or "")[::2]
            ),
        ]
        for label, text in written:
            for source in sources:
                for run in copied_ngrams(text, source):
                    errors.append(f"[no_verbatim_copy] {label}: paraphrase {run!r}")
    return errors


def headings_distractors(section: Section) -> list[str]:
    names = section.names
    errors = []
    allowed = {f"Paragraph {label}" for label in section.paragraphs}
    for group in section.groups:
        if group.type != QuestionType.MATCHING_HEADINGS:
            continue
        options = group.options or []
        prefix = f"[headings_distractors] {names[group.id]}:"
        if len(options) < len(group.questions) + MIN_EXTRA_HEADINGS:
            errors.append(f"{prefix} include at least {MIN_EXTRA_HEADINGS} extra headings")
        starts: dict[tuple[str, ...], list[str]] = {}
        for option in options:
            words = _WORD.findall(normalize_for_match(option.text))[:4]
            starts.setdefault(tuple(words), []).append(option.key)
        errors.extend(
            f"{prefix} headings {', '.join(keys)} share their first four words {' '.join(words)!r}"
            for words, keys in starts.items()
            if len(keys) > 1
        )
        items = [str(q.prompt.get("item", "")).strip() for q in group.questions]
        if len(set(items)) != len(items) or not set(items) <= allowed:
            errors.append(f"{prefix} name a different paragraph for each item")
    return errors


def mcq_options(section: Section) -> list[str]:
    names = section.names
    errors = []
    for group in section.groups:
        if group.type not in _MCQ_SIZES:
            continue
        low, high = _MCQ_SIZES[group.type]
        options = group.options or []
        keys = {normalize_for_match(o.key) for o in options}
        texts = {normalize_for_match(o.text) for o in options}
        if not (low <= len(options) <= high and len(keys) == len(texts) == len(options)):
            errors.append(f"[mcq_options] {names[group.id]}: need {low}-{high} distinct options")
    return errors


def question_count(section: Section) -> list[str]:
    actual = [(g.type, len(g.questions)) for g in section.groups]
    total = sum(size for _, size in actual)
    if not section.blueprint:
        target = _SECTION_COUNTS[section.section_no]
        return [] if total == target else [f"[question_count] expected {target} items, got {total}"]

    # R-19 emits one single-choice group per slot, and pairs plus a final
    # triple for odd multiple-choice allocations. All other groups stay whole.
    expected: list[tuple[QuestionType, int]] = []
    for item in section.blueprint:
        raw_type, count = item.get("type"), item.get("count")
        if not isinstance(raw_type, str) or raw_type not in QuestionType:
            return [f"[question_count] unknown question type {raw_type!r}"]
        kind = QuestionType(raw_type)
        if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= total:
            return [f"[question_count] invalid allocation for {kind}"]
        if kind == QuestionType.MCQ_SINGLE:
            expected.extend([(kind, 1)] * count)
            continue
        if kind == QuestionType.MCQ_MULTI:
            if count < 2:
                return ["[question_count] mcq_multi needs at least two slots"]
            while count > 3:
                expected.append((kind, 2))
                count -= 2
        expected.append((kind, count))
    if actual != expected:
        return [f"[question_count] section {section.section_no}: expected {expected}, got {actual}"]
    return []


def passage_words(content: Section | ReadingTestContent) -> list[str]:
    if isinstance(content, ReadingTestContent):
        count = sum(word_count(s.passage.texts) for s in content.sections)
        low, high = 2150, 2750
        label = "whole test"
    else:
        count = word_count(content.texts)
        low, high = word_range(content.exam_type, content.section_no)
        label = f"section {content.section_no}"
    if low <= count <= high:
        return []
    return [f"[passage_words] {label}: expected {low}-{high} words, got {count}"]


def paragraph_labels(section: Section) -> list[str]:
    labels = [p.label for text in section.texts for p in text.paragraphs]
    if (
        not labels
        or any(not t.paragraphs for t in section.texts)
        or labels != list(ascii_uppercase[: len(labels)])
    ):
        return [
            "[paragraph_labels] label paragraphs A, B, C ... across texts without gaps or repeats"
        ]
    return []


RULES: tuple[Callable[[Section], list[str]], ...] = (
    quote_in_paragraph,
    answer_in_passage,
    tfng_mix,
    evidence_role,
    group_order,
    no_verbatim_copy,
    headings_distractors,
    mcq_options,
    question_count,
    passage_words,
    paragraph_labels,
)


def validate_section(section: Section) -> list[str]:
    return [message for rule in RULES for message in rule(section)]


def validate_test(
    test: ReadingTestContent, blueprints: Mapping[int, Blueprint] | None = None
) -> list[str]:
    errors = passage_words(test)
    for s in test.sections:
        section = Section(
            test.exam_type,
            s.section_no,
            s.passage.texts,
            s.groups,
            blueprints[s.section_no] if blueprints else (),
        )
        errors.extend(validate_section(section))
    return errors
