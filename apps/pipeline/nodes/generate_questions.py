"""Question generation: pipeline node 7 (MASTER_CONTEXT §9, L-14).

For each blueprint entry the LLM writes question groups from the full section transcript.
Code then numbers the questions, gives them ids and checks them against the §6 contract
and the Rule Book. Groups leave this node without evidence or accepted answers: key and
evidence extraction (L-15) adds those.
"""

import logging
import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from string import Template
from typing import Any, Protocol, Self
from uuid import UUID, uuid4

from models import TypableText
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from listening_core.grading import grade_question
from listening_core.llm.client import StructuredLLM
from listening_core.schemas.answers import ChoiceAnswer, TextAnswer
from listening_core.schemas.grading import ReasonCode
from listening_core.schemas.question_bank import (
    LABELLING_TYPES,
    MAX_QUESTION_NUMBER,
    TEMPLATE_PLACEHOLDER,
    TEXT_ANSWER_TYPES,
    Option,
    QuestionGroup,
    QuestionType,
    WordLimit,
    is_text_answer,
)
from listening_core.schemas.transcript import Transcript
from listening_core.transcripts import full_text

_PIPELINE_DIR = Path(__file__).resolve().parents[1]
_PROMPT_DIR = _PIPELINE_DIR / "prompts"
DEFAULT_RULEBOOK = _PIPELINE_DIR.parents[1] / "docs" / "rulebook" / "generation.md"

logger = logging.getLogger(__name__)
MAX_WRITER_ATTEMPTS = 4
TEMPERATURE = 0.4  # §10: questions
_MAX_TOKENS = 4000
COPY_LIMIT_WORDS = 8  # R-GEN-03
QUESTIONS_PER_SECTION = 10  # §4

_PROMPT_FILES: dict[QuestionType, str] = {
    **dict.fromkeys(TEXT_ANSWER_TYPES, "qgen_completion.v2.md"),
    QuestionType.MCQ_SINGLE: "qgen_mcq.v2.md",
    QuestionType.MCQ_MULTI: "qgen_mcq.v2.md",
    QuestionType.MATCHING: "qgen_matching.v2.md",
    **dict.fromkeys(LABELLING_TYPES, "qgen_labelling.v1.md"),
}
_PROMPT_KEYS: dict[QuestionType, str] = {  # R-GEN-14
    **dict.fromkeys(TEXT_ANSWER_TYPES, "label"),
    QuestionType.MCQ_SINGLE: "stem",
    QuestionType.MCQ_MULTI: "stem",
    QuestionType.MATCHING: "item",
    **dict.fromkeys(LABELLING_TYPES, "item"),
}
_TEMPLATE_TYPES = frozenset(
    {
        QuestionType.FORM_COMPLETION,
        QuestionType.NOTE_COMPLETION,
        QuestionType.TABLE_COMPLETION,
        QuestionType.FLOW_CHART_COMPLETION,
        QuestionType.SUMMARY_COMPLETION,
    }
)
_OPTION_COUNTS = {  # exact number of options
    QuestionType.MCQ_SINGLE: (3, "R-GEN-120"),
    QuestionType.MCQ_MULTI: (5, "R-GEN-130"),
}
_EXTRA_OPTIONS = {  # fewest options beyond the number of items
    QuestionType.MATCHING: (1, "R-GEN-141"),
    QuestionType.MAP_LABELLING: (2, "R-GEN-151"),
    QuestionType.PLAN_LABELLING: (2, "R-GEN-161"),
    QuestionType.DIAGRAM_LABELLING: (1, "R-GEN-171"),
}
# General rules for writing questions. R-GEN-10, R-GEN-12 and R-GEN-16 (accepted answers,
# difficulty, evidence) belong to key and evidence extraction (L-15).
_GENERAL_RULE_IDS = tuple(f"R-GEN-{n:02d}" for n in (1, 2, 3, 4, 5, 6, 11, 13, 14, 17))
_TEXT_RULE_IDS = ("R-GEN-07", "R-GEN-08", "R-GEN-09", "R-GEN-15")
_CHOICE_RULE_IDS = ("R-GEN-18",)

_RULE_LINE = re.compile(r"^\s*[-*]\s+\*\*(R-GEN-\d+)\*\*\s+(.*\S)\s*$")
_HEADING = re.compile(r"^#{1,6}\s+`?([^`]*?)`?\s*$")
_FRONT_MATTER = re.compile(r"\A---\s*\n(?P<header>.*?)\n---\s*\n(?P<body>.*)\Z", re.DOTALL)
_HEADER_FIELD = re.compile(r"(?m)^(name|version):\s*(\S+)\s*$")
_USER_MARKER = "<!-- user-prompt -->"
_WORD = re.compile(r"[^\W_]+")
_DROP_APOSTROPHES = str.maketrans("", "", "'\u2018\u2019\u02bc`")


class QuestionGenerationError(RuntimeError):
    """The writer's groups still broke the checks after every retry with feedback."""

    def __init__(self, question_type: QuestionType, errors: Sequence[str]) -> None:
        self.question_type = question_type
        self.errors = list(errors)
        super().__init__(f"{question_type} questions failed checks: " + "; ".join(errors))


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GroupRequest(_Strict):
    """One blueprint slice entry, as in L-13's question plan (R-STR-23)."""

    type: QuestionType
    count: int = Field(ge=1, le=QUESTIONS_PER_SECTION)


class GeneratedQuestion(_Strict):
    """What the writer chooses for one question (a subset of §6 ``Question``)."""

    prompt: dict[str, TypableText]
    correct_answer: TypableText


class GeneratedGroup(_Strict):
    """What the writer chooses for one group (a subset of §6 ``QuestionGroup``)."""

    type: QuestionType
    instructions: str
    word_limit: WordLimit | None = None
    options: list[Option] | None = None
    n_correct: int | None = None
    allow_reuse: bool = False
    # {{Q:k}} marks the k-th question of the group; code links it to the question id.
    template: str | None = None
    questions: list[GeneratedQuestion]


class GeneratedGroups(_Strict):
    """The structured output requested from the LLM."""

    groups: list[GeneratedGroup]


class DraftQuestion(_Strict):
    """A §6 question before L-15 adds evidence and accepted answers."""

    id: UUID
    number: int = Field(ge=1, le=MAX_QUESTION_NUMBER)
    type: QuestionType
    prompt: dict[str, str]
    correct_answer: str


class DraftGroup(_Strict):
    """A §6 group whose questions still need evidence and accepted answers (L-15)."""

    id: UUID
    type: QuestionType
    instructions: str
    word_limit: WordLimit | None
    options: list[Option] | None
    n_correct: int | None
    allow_reuse: bool
    image_key: str | None
    template: str | None
    questions: list[DraftQuestion]
    prompt_versions: dict[str, int]  # stored in questions.prompt_versions (§5)


# ---------------------------------------------------------------- Rule Book


@dataclass(frozen=True)
class Rule:
    rule_id: str
    text: str
    question_type: QuestionType | None  # the `### <type>` subsection, None for general rules


def load_generation_rules(path: Path = DEFAULT_RULEBOOK) -> list[Rule]:
    """Parse every ``- **R-GEN-nn** ...`` rule in generation.md with its type subsection."""
    rules: list[Rule] = []
    section: QuestionType | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if heading := _HEADING.match(line):
            section = _as_question_type(heading.group(1))
        elif rule := _RULE_LINE.match(line):
            rules.append(Rule(rule.group(1), rule.group(2), section))
    return rules


def rules_for_type(question_type: QuestionType, rules: Sequence[Rule]) -> list[Rule]:
    """Return the general writing rules plus the rules of the type's own subsection."""
    family = _TEXT_RULE_IDS if is_text_answer(question_type) else _CHOICE_RULE_IDS
    by_id = {rule.rule_id: rule for rule in rules}
    wanted = (*_GENERAL_RULE_IDS, *family)
    missing = [rule_id for rule_id in wanted if rule_id not in by_id]
    specific = [rule for rule in rules if rule.question_type == question_type]
    if missing or not specific:
        raise ValueError(
            f"generation.md is missing rules for {question_type}: {missing or 'its subsection'}"
        )
    return [by_id[rule_id] for rule_id in wanted] + specific


def _as_question_type(name: str) -> QuestionType | None:
    try:
        return QuestionType(name)
    except ValueError:
        return None


# ---------------------------------------------------------------- copied phrases (R-GEN-03)


def copied_ngrams(text: str, source: str, n: int = COPY_LIMIT_WORDS) -> list[str]:
    """Return each run of ``n`` or more consecutive words of ``text`` that ``source`` contains.

    Case, punctuation and apostrophes are ignored. The validator (L-16) reuses this for its
    ``copies_transcript`` rule.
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


# ---------------------------------------------------------------- prompts


@dataclass(frozen=True)
class QuestionPrompt:
    system: str
    user: str
    name: str
    version: int


def render_question_prompt(
    *,
    request: GroupRequest,
    section_no: int,
    transcript: Transcript,
    first_number: int,
    previous: Sequence[DraftGroup | QuestionGroup],
    validator_feedback: str,
    rules: Sequence[Rule],
) -> QuestionPrompt:
    """Render the family prompt for one blueprint entry."""
    name, version, system_template, user_template = _load_prompt(_PROMPT_FILES[request.type])
    sizes = group_sizes(request)
    rule_lines = "\n".join(f"- {r.rule_id} {r.text}" for r in rules_for_type(request.type, rules))
    system = Template(system_template).substitute(rules=rule_lines)
    user = Template(user_template).substitute(
        section_no=section_no,
        question_type=request.type.value,
        group_shape=_shape_text(request.type, sizes),
        first_number=first_number,
        last_number=first_number + request.count - 1,
        previous_questions=_describe(previous),
        validator_feedback=validator_feedback.strip() or "None.",
        transcript=full_text(transcript),
    )
    return QuestionPrompt(system.strip(), user.strip(), name, version)


def group_sizes(request: GroupRequest) -> list[int]:
    """Questions per group: mcq_single has one per group, mcq_multi two (one group of three
    when the count is odd), every other type one group (R-GEN-120, R-GEN-130)."""
    if request.type == QuestionType.MCQ_SINGLE:
        return [1] * request.count
    if request.type == QuestionType.MCQ_MULTI:
        if request.count < 2:
            raise ValueError("mcq_multi needs a count of at least 2 (R-STR-23)")
        threes = request.count % 2
        return [2] * (request.count // 2 - threes) + [3] * threes
    return [request.count]


def _shape_text(question_type: QuestionType, sizes: Sequence[int]) -> str:
    counts = ", ".join(str(size) for size in sizes)
    text = (
        f"{len(sizes)} group(s) of type {question_type.value} with exactly these numbers of "
        f"questions, in order: {counts}."
    )
    if question_type == QuestionType.MCQ_MULTI:
        text += " Each group's n_correct equals its number of questions."
    return text


def _describe(groups: Sequence[DraftGroup | QuestionGroup]) -> str:
    lines = []
    for group in groups:
        options = {option.key: option.text for option in group.options or []}
        for question in group.questions:
            cue = " / ".join(question.prompt.values())
            answer = question.correct_answer
            if answer in options:
                answer = f"{answer} ({options[answer]})"
            lines.append(f"Q{question.number} ({group.type.value}): {cue} -> {answer}")
    return "\n".join(lines) or "None."


@cache
def _load_prompt(file_name: str) -> tuple[str, int, str, str]:
    content = (_PROMPT_DIR / file_name).read_text(encoding="utf-8")
    match = _FRONT_MATTER.match(content)
    if match is None:
        raise ValueError(f"{file_name} must start with YAML front matter")
    header = dict(_HEADER_FIELD.findall(match.group("header")))
    if "name" not in header or not header.get("version", "").isdecimal():
        raise ValueError(f"{file_name} front matter needs a name and a numeric version")
    body = match.group("body")
    if body.count(_USER_MARKER) != 1:
        raise ValueError(f"{file_name} must contain exactly one user-prompt marker")
    system, user = body.split(_USER_MARKER)
    return header["name"], int(header["version"]), system, user


# ---------------------------------------------------------------- generation


def generate_section_questions(
    llm: StructuredLLM,
    *,
    section_no: int,
    transcript: Transcript,
    blueprint_slice: Sequence[Mapping[str, Any]],
    model: str,
    validator_feedback: str = "",
    start_number: int | None = None,
    rules: Sequence[Rule] | None = None,
    last_attempt: Sequence[QuestionGroup] = (),
) -> list[DraftGroup | QuestionGroup]:
    """Write the groups of one section, numbered from ``start_number`` in blueprint order.

    ``start_number`` defaults to the section's first number (1, 11, 21 or 31; §4).
    ``last_attempt`` holds the validated groups of a rejected attempt. A blueprint entry whose
    questions all passed is not written again: its groups are returned unchanged. For the
    others the writer sees its rejected groups next to the feedback.
    """
    if not 1 <= section_no <= 4:
        raise ValueError("section_no must be between 1 and 4")
    requests = [GroupRequest.model_validate(item) for item in blueprint_slice]
    total = sum(request.count for request in requests)
    if not requests or total > QUESTIONS_PER_SECTION:
        raise ValueError(f"blueprint_slice must ask for 1-{QUESTIONS_PER_SECTION} questions")
    first = (section_no - 1) * QUESTIONS_PER_SECTION + 1 if start_number is None else start_number
    if first < 1 or first + total - 1 > MAX_QUESTION_NUMBER:
        raise ValueError(f"questions must be numbered within 1-{MAX_QUESTION_NUMBER}")
    for request in requests:
        group_sizes(request)  # reject a bad mcq_multi count before any LLM call
    all_rules = list(rules) if rules is not None else load_generation_rules()

    plan: list[tuple[GroupRequest, int, list[QuestionGroup]]] = []
    number = first
    for request in requests:
        plan.append((request, number, _groups_for(last_attempt, request, number)))
        number += request.count

    groups: list[DraftGroup | QuestionGroup] = []
    for index, (request, first_number, old) in enumerate(plan):
        if _passed(old):
            groups += old
            continue
        later = [
            g for _, _, later_old in plan[index + 1 :] if _passed(later_old) for g in later_old
        ]
        groups += _generate_request(
            llm,
            request,
            section_no=section_no,
            transcript=transcript,
            first_number=first_number,
            previous=[*groups, *later],
            validator_feedback=_with_rejected(validator_feedback, old),
            rules=all_rules,
            model=model,
        )
    return groups


def _groups_for(
    groups: Sequence[QuestionGroup], request: GroupRequest, first_number: int
) -> list[QuestionGroup]:
    """The groups that answer the whole request, or none."""
    wanted = set(range(first_number, first_number + request.count))
    found = [
        g for g in groups if g.type == request.type and wanted >= {q.number for q in g.questions}
    ]
    return found if sum(len(group.questions) for group in found) == request.count else []


def _passed(groups: Sequence[QuestionGroup]) -> bool:
    return bool(groups) and all(q.status == "validated" for g in groups for q in g.questions)


def _with_rejected(feedback: str, rejected: Sequence[QuestionGroup]) -> str:
    if not feedback.strip() or not rejected:
        return feedback
    answer = GeneratedGroups(groups=[_as_generated(group) for group in rejected])
    return (
        f"{feedback.strip()}\n"
        "These are the rejected groups. The audio cannot change, so change the questions. Keep "
        "the ones that the feedback does not name. Replace each named one: give it a clearer "
        "cue, or test another fact. Returned unchanged, it will be rejected again.\n"
        f"{answer.model_dump_json(exclude_none=True)}"
    )


def _as_generated(group: QuestionGroup) -> GeneratedGroup:
    """The group as the writer returned it, with ``{{Q:k}}`` gaps."""
    position = {str(question.id): k for k, question in enumerate(group.questions, start=1)}
    template = group.template and TEMPLATE_PLACEHOLDER.sub(
        lambda m: f"{{{{Q:{position[m.group(1).strip()]}}}}}", group.template
    )
    return GeneratedGroup(
        type=group.type,
        instructions=group.instructions,
        word_limit=group.word_limit,
        options=group.options,
        n_correct=group.n_correct,
        allow_reuse=group.allow_reuse,
        template=template,
        questions=[
            GeneratedQuestion.model_validate(q.model_dump(include={"prompt", "correct_answer"}))
            for q in group.questions
        ],
    )


def _generate_request(
    llm: StructuredLLM,
    request: GroupRequest,
    *,
    section_no: int,
    transcript: Transcript,
    first_number: int,
    previous: Sequence[DraftGroup | QuestionGroup],
    validator_feedback: str,
    rules: Sequence[Rule],
    model: str,
) -> list[DraftGroup]:
    """Ask, check, and ask again with the check errors as feedback, up to a limit."""
    feedback = validator_feedback
    errors: list[str] = []
    for _attempt in range(MAX_WRITER_ATTEMPTS):
        prompt = render_question_prompt(
            request=request,
            section_no=section_no,
            transcript=transcript,
            first_number=first_number,
            previous=previous,
            validator_feedback=feedback,
            rules=rules,
        )
        generated = llm.generate_structured(
            GeneratedGroups,
            prompt.system,
            prompt.user,
            model=model,
            temperature=TEMPERATURE,
            max_tokens=_MAX_TOKENS,
        )
        drafts, errors = build_drafts(
            generated,
            request,
            first_number=first_number,
            transcript=transcript,
            prompt_versions={prompt.name: prompt.version},
        )
        if not errors:
            return drafts
        logger.info("%s questions rejected: %s", request.type, "; ".join(errors))
        checks = "\n".join(f"- {error}" for error in errors)
        feedback = "\n".join(
            part
            for part in (
                validator_feedback.strip(),
                f"Your last answer broke these checks:\n{checks}",
                "Correct only what they name and keep the rest of your last answer:\n"
                + generated.model_dump_json(exclude_none=True),
            )
            if part
        )
    raise QuestionGenerationError(request.type, errors)


def build_drafts(
    generated: GeneratedGroups,
    request: GroupRequest,
    *,
    first_number: int,
    transcript: Transcript,
    prompt_versions: Mapping[str, int],
) -> tuple[list[DraftGroup], list[str]]:
    """Number and link the writer's groups and check them; returns (drafts, errors)."""
    errors = _shape_errors(generated, request)
    if errors:
        return [], errors
    source = "\n".join(segment.text for segment in transcript.segments)
    drafts: list[DraftGroup] = []
    number = first_number
    for index, group in enumerate(generated.groups, start=1):
        draft = _to_draft(group, number, prompt_versions)
        errors += [f"Group {index}: {error}" for error in _group_errors(group, draft, source)]
        drafts.append(draft)
        number += len(group.questions)
    return ([], errors) if errors else (drafts, [])


def _shape_errors(generated: GeneratedGroups, request: GroupRequest) -> list[str]:
    sizes = group_sizes(request)
    if len(generated.groups) != len(sizes):
        return [f"Expected {len(sizes)} group(s), got {len(generated.groups)}."]
    errors = []
    for index, (group, size) in enumerate(zip(generated.groups, sizes, strict=True), start=1):
        if group.type != request.type:
            errors.append(f"Group {index} has type {group.type}, expected {request.type}.")
        if len(group.questions) != size:
            errors.append(f"Group {index} has {len(group.questions)} questions, expected {size}.")
    return errors


def _to_draft(
    group: GeneratedGroup, first_number: int, prompt_versions: Mapping[str, int]
) -> DraftGroup:
    group_id = uuid4()
    question_ids = [uuid4() for _ in group.questions]
    return DraftGroup(
        id=group_id,
        type=group.type,
        instructions=group.instructions.strip(),
        word_limit=group.word_limit,
        options=group.options,
        n_correct=group.n_correct,
        allow_reuse=group.allow_reuse,
        # The image is drawn later; the placeholder key marks where it will be stored.
        image_key=f"placeholders/{group_id}.png" if group.type in LABELLING_TYPES else None,
        template=_link_template(group.template, question_ids),
        questions=[
            DraftQuestion(
                id=question_id,
                number=first_number + offset,
                type=group.type,
                prompt={key: value.strip() for key, value in question.prompt.items()},
                correct_answer=question.correct_answer.strip(),
            )
            for offset, (question_id, question) in enumerate(
                zip(question_ids, group.questions, strict=True)
            )
        ],
        prompt_versions=dict(prompt_versions),
    )


def _link_template(template: str | None, question_ids: Sequence[UUID]) -> str | None:
    if template is None or not template.strip():
        return None

    def link(match: re.Match[str]) -> str:
        ref = match.group(1).strip()
        if ref.isdecimal() and 1 <= int(ref) <= len(question_ids):
            return f"{{{{Q:{question_ids[int(ref) - 1]}}}}}"
        return match.group(0)

    return TEMPLATE_PLACEHOLDER.sub(link, template)


# ---------------------------------------------------------------- checks


def _group_errors(group: GeneratedGroup, draft: DraftGroup, source: str) -> list[str]:
    checks: tuple[Callable[[GeneratedGroup], list[str]], ...] = (
        _prompt_key_errors,
        _template_errors,
        _option_count_errors,
        _distinct_key_errors,
        _mcq_multi_stem_errors,
    )
    errors = [error for check in checks for error in check(group)]
    probe, contract_errors = to_question_group(draft)
    errors += contract_errors
    if probe is not None:
        errors += _key_grading_errors(probe)
    errors += _copy_errors(group, source)
    return errors


def to_question_group(draft: DraftGroup) -> tuple[QuestionGroup | None, list[str]]:
    """Validate a draft against the §6 contract with placeholder evidence.

    Evidence and accepted answers come from L-15; here the evidence is a dummy and the only
    accepted answer is the key, so every other §6 rule is checked now.
    """
    data = draft.model_dump(exclude={"prompt_versions"})
    for question in data["questions"]:
        text_type = is_text_answer(question["type"])
        question["accepted_answers"] = [question["correct_answer"]] if text_type else []
        question["evidence"] = {"start_s": 0.0, "end_s": 1.0, "quote": ""}
    try:
        return QuestionGroup.model_validate(data), []
    except ValidationError as exc:
        return None, [str(error["msg"]).removeprefix("Value error, ") for error in exc.errors()]


def _prompt_key_errors(group: GeneratedGroup) -> list[str]:
    key = _PROMPT_KEYS[group.type]
    return [
        f"Question {index}: prompt must be {{{key!r}: ...}} with non-empty text (R-GEN-14)."
        for index, question in enumerate(group.questions, start=1)
        if set(question.prompt) != {key} or not question.prompt[key].strip()
    ]


def _template_errors(group: GeneratedGroup) -> list[str]:
    has_template = bool(group.template and group.template.strip())
    if group.type not in _TEMPLATE_TYPES:
        return [f"{group.type} groups must not have a template."] if has_template else []
    if not has_template:
        return [f"{group.type} groups need a template (R-GEN-15)."]
    assert group.template is not None
    refs = [ref.strip() for ref in TEMPLATE_PLACEHOLDER.findall(group.template)]
    expected = [str(k) for k in range(1, len(group.questions) + 1)]
    if refs != expected:
        return [
            f"The template must contain {{{{Q:1}}}} to {{{{Q:{len(expected)}}}}} once each, "
            f"in question order (R-GEN-15); found {refs}."
        ]
    return []


def _option_count_errors(group: GeneratedGroup) -> list[str]:
    count = len(group.options or [])
    if group.type in _OPTION_COUNTS:
        expected, rule_id = _OPTION_COUNTS[group.type]
        if count != expected:
            return [f"{group.type} needs exactly {expected} options, got {count} ({rule_id})."]
    if group.type in _EXTRA_OPTIONS and not (
        group.type == QuestionType.MATCHING and group.allow_reuse
    ):
        extra, rule_id = _EXTRA_OPTIONS[group.type]
        if count < len(group.questions) + extra:
            return [
                f"{group.type} needs at least {len(group.questions) + extra} options for "
                f"{len(group.questions)} items, got {count} ({rule_id})."
            ]
    return []


def _distinct_key_errors(group: GeneratedGroup) -> list[str]:
    one_letter_each = group.type in LABELLING_TYPES or (
        group.type == QuestionType.MATCHING and not group.allow_reuse
    )
    keys = [question.correct_answer.strip().upper() for question in group.questions]
    if one_letter_each and len(set(keys)) != len(keys):
        return [f"Every item needs a different correct letter, got {keys}."]
    return []


def _mcq_multi_stem_errors(group: GeneratedGroup) -> list[str]:
    if group.type != QuestionType.MCQ_MULTI:
        return []
    stems = {" ".join(question.prompt.get("stem", "").split()) for question in group.questions}
    return (
        []
        if len(stems) == 1
        else ["All mcq_multi questions in a group share one stem (R-GEN-130)."]
    )


def _key_grading_errors(group: QuestionGroup) -> list[str]:
    """The real grader must mark each key correct when a learner types it (R-GEN-09)."""
    errors = []
    for question in group.questions:
        answer = question.correct_keys()[0]
        try:
            response: TextAnswer | ChoiceAnswer = (
                TextAnswer(text=answer)
                if is_text_answer(question.type)
                else ChoiceAnswer(choice=answer)
            )
        except ValidationError:
            errors.append(f"Question {question.number}: correct_answer is too long.")
            continue
        reason = grade_question(question, group, response).reason_code
        if reason == ReasonCode.EXCEEDS_WORD_LIMIT:
            errors.append(
                f"Question {question.number}: correct_answer {answer!r} breaks the word limit "
                "(R-GEN-09)."
            )
        elif reason != ReasonCode.CORRECT:
            errors.append(f"Question {question.number}: correct_answer {answer!r} is {reason}.")
    return errors


def _copy_errors(group: GeneratedGroup, source: str) -> list[str]:
    texts = [value for question in group.questions for value in question.prompt.values()]
    texts += [option.text for option in group.options or []]
    if group.template:
        texts += TEMPLATE_PLACEHOLDER.split(group.template)[::2]
    copied = [run for text in texts for run in copied_ngrams(text, source)]
    return [
        f"Copies {COPY_LIMIT_WORDS}+ words from the transcript: {run!r} (R-GEN-03)."
        for run in copied
    ]


# ---------------------------------------------------------------- pipeline node


class QuestionState(Protocol):
    """The ``GenerationState`` fields (§9) this node reads and writes.

    GenerationState is not defined yet; any Pydantic state with these fields works.
    """

    @property
    def section_no(self) -> int: ...

    @property
    def transcript(self) -> Transcript | None: ...

    @property
    def blueprint_slice(self) -> Sequence[Mapping[str, Any]]: ...

    @property
    def validation(self) -> object: ...

    def model_copy(
        self, *, update: Mapping[str, Any] | None = None, deep: bool = False
    ) -> Self: ...


def generate_questions[StateT: QuestionState](
    state: StateT,
    *,
    llm: StructuredLLM,
    model: str,
    rules: Sequence[Rule] | None = None,
    last_attempt: Sequence[QuestionGroup] = (),
) -> StateT:
    """Write the section's groups and put them in ``state.groups``.

    On a retry after validation, the validator's feedback is passed to every prompt and the
    groups in ``last_attempt`` that passed are kept (see ``generate_section_questions``). Bind
    ``llm`` and ``model`` (LLM_MODEL_GENERATOR) with ``functools.partial`` in the graph.
    """
    if state.transcript is None:
        raise ValueError("generate_questions needs state.transcript (stored by store_transcript)")
    groups = generate_section_questions(
        llm,
        section_no=state.section_no,
        transcript=state.transcript,
        blueprint_slice=state.blueprint_slice,
        model=model,
        validator_feedback=validator_feedback_text(state.validation),
        rules=rules,
        last_attempt=last_attempt,
    )
    return state.model_copy(update={"groups": groups})


def validator_feedback_text(validation: object) -> str:
    """Turn the previous validation result into prompt feedback."""
    # TODO(L-16): replace when merged. Read the feedback strings from L-16's result.
    if validation is None:
        return ""
    if isinstance(validation, str):
        return validation.strip()
    if isinstance(validation, Sequence) and all(isinstance(item, str) for item in validation):
        return "\n".join(f"- {item.strip()}" for item in validation if item.strip())
    raise TypeError("state.validation must be None, a string or a list of strings")
