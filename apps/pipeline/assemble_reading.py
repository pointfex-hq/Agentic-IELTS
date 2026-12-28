"""Assemble three validated Reading sections into one draft test, numbered 1-40 (§R8, R-23)."""

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import count
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import or_, select
from sqlalchemy.orm import Session
from validation.reading_rules import Section as RuleSection
from validation.reading_rules import passage_words, question_count

from listening_core.db.models import ListeningTest, Passage, Section
from listening_core.db.models import Question as QuestionRecord
from listening_core.db.models import QuestionGroup as QuestionGroupRecord
from listening_core.schemas.question_bank import MAX_QUESTION_NUMBER, TEMPLATE_PLACEHOLDER
from listening_core.schemas.reading import (
    SECTION_NUMBERS,
    ReadingSectionContent,
    ReadingTestContent,
)

# Validated by the pipeline, or already approved by a reviewer, as in the Listening assembly.
ASSEMBLABLE_STATUSES = frozenset({"validated", "approved"})
_EXAM_NAMES = {"academic": "Academic", "general": "General Training"}


class AssemblyError(ValueError):
    """Every rule the chosen sections break. Each entry starts with ``[rule_id]``."""

    def __init__(self, errors: Sequence[str]) -> None:
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


@dataclass(frozen=True)
class _Source:
    section: Section
    passage: Passage
    groups: list[tuple[QuestionGroupRecord, list[QuestionRecord]]]

    @property
    def questions(self) -> list[QuestionRecord]:
        return [question for _, questions in self.groups for question in questions]


def assemble_reading(session_factory: Callable[[], Session], section_ids: Sequence[UUID]) -> UUID:
    """Copy three validated sections, given in any order, into a new draft test, atomically.

    The new sections link the same passages. The source rows are never changed.
    Raises ``AssemblyError`` with every broken rule.
    """
    with session_factory() as session, session.begin():
        sources, errors = _load(session, section_ids)
        errors += _check(sources)
        if errors:
            raise AssemblyError(errors)
        return _copy(session, sources)


def _load(session: Session, section_ids: Sequence[UUID]) -> tuple[list[_Source], list[str]]:
    """The Reading sections in section order, and what is wrong with the selection itself."""
    errors: list[str] = []
    wanted = set(section_ids)
    if len(section_ids) != len(SECTION_NUMBERS):
        errors.append(
            f"[reading_three_sections] a Reading test has exactly {len(SECTION_NUMBERS)} "
            f"sections, got {len(section_ids)}"
        )
    if len(wanted) != len(section_ids):
        errors.append("[section_already_used] the same section is listed more than once")
    # The lock makes a second assembly of the same section wait here, and then see the first.
    # A fixed order keeps two assemblies from blocking each other.
    sections = session.scalars(
        select(Section).where(Section.id.in_(wanted)).order_by(Section.id).with_for_update()
    ).all()
    if missing := wanted - {section.id for section in sections}:
        errors.append(f"[section_not_found] {', '.join(sorted(map(str, missing)))}")
    sources = []
    for section in sorted(sections, key=lambda s: (s.section_no, s.id)):
        if section.passage_id is None:
            errors.append(f"[passage_section_match] section {section.id} has no Reading passage")
            continue
        if _in_use(session, section):
            errors.append(
                f"[section_already_used] section {section.section_no} ({section.id}) "
                "is already part of a test"
            )
        groups = session.scalars(
            select(QuestionGroupRecord)
            .where(QuestionGroupRecord.section_id == section.id)
            .order_by(QuestionGroupRecord.position)
        ).all()
        sources.append(
            _Source(
                section,
                session.get_one(Passage, section.passage_id),
                [
                    (
                        group,
                        list(
                            session.scalars(
                                select(QuestionRecord)
                                .where(QuestionRecord.group_id == group.id)
                                .order_by(QuestionRecord.number)
                            )
                        ),
                    )
                    for group in groups
                ],
            )
        )
    return sources, errors


def _in_use(session: Session, section: Section) -> bool:
    """A saved section is alone in its draft test and is the only one with its passage."""
    other = select(Section.id).where(
        Section.id != section.id,
        or_(Section.passage_id == section.passage_id, Section.test_id == section.test_id),
    )
    if session.scalar(other.limit(1)) is not None:
        return True
    return session.get_one(ListeningTest, section.test_id).status != "draft"


def _check(sources: Sequence[_Source]) -> list[str]:
    errors: list[str] = []
    contents: list[ReadingSectionContent] = []
    for source in sources:
        name = f"section {source.section.section_no} ({source.section.id})"
        statuses = {source.passage.status, *(q.status for q in source.questions)}
        if not statuses <= ASSEMBLABLE_STATUSES:
            errors.append(
                f"[section_not_validated] {name} has a draft or rejected passage or question"
            )
        try:
            content = _content(source)
        except ValidationError as exc:
            errors += [f"{error} in {name}" for error in _rule_errors(exc)]
            continue
        contents.append(content)
        rules = RuleSection(
            content.passage.exam_type, content.section_no, content.passage.texts, content.groups
        )
        errors += [f"{error} in {name}" for error in question_count(rules)]

    section_nos = [source.section.section_no for source in sources]
    if section_nos != SECTION_NUMBERS:
        errors.append(
            f"[reading_section_numbers] sections must be {SECTION_NUMBERS}, got {section_nos}"
        )
    if len(exam_types := {source.passage.exam_type for source in sources}) > 1:
        errors.append(
            f"[passage_exam_type_match] all sections need one exam type, got {sorted(exam_types)}"
        )
    total = sum(len(source.questions) for source in sources)
    if total != MAX_QUESTION_NUMBER:
        errors.append(f"[question_count] expected {MAX_QUESTION_NUMBER} questions, got {total}")
    if len(contents) == len(SECTION_NUMBERS):
        # Not validated as a test: the word total is reported next to the errors above.
        errors += passage_words(
            ReadingTestContent.model_construct(
                title="", exam_type=contents[0].passage.exam_type, sections=contents
            )
        )
    return errors


def _rule_errors(exc: ValidationError) -> list[str]:
    messages = [
        item["msg"].removeprefix("Value error, ")
        for item in exc.errors(include_url=False, include_input=False)
    ]
    return [m if m.startswith("[") else f"[section_content] {m}" for m in messages]


def _content(source: _Source) -> ReadingSectionContent:
    """The stored rows as the R-02 schema, which checks the passage, evidence and groups."""
    passage = source.passage
    return ReadingSectionContent.model_validate(
        {
            "section_no": source.section.section_no,
            "instructions": source.section.instructions,
            "passage": {
                "id": passage.id,
                "exam_type": passage.exam_type,
                "section_no": passage.section_no,
                "title": passage.title,
                "topic": passage.topic,
                "texts": passage.texts,
                "word_count": passage.word_count,
                "difficulty": passage.difficulty,
                "glossary": passage.glossary,
            },
            "groups": [
                {
                    "id": group.id,
                    "type": group.type,
                    "instructions": group.instructions,
                    "word_limit": group.word_limit,
                    "options": group.options,
                    "n_correct": group.n_correct,
                    "allow_reuse": group.allow_reuse,
                    "image_key": group.image_key,
                    "template": group.template,
                    "questions": [
                        {
                            "id": question.id,
                            "number": question.number,
                            "type": group.type,
                            "prompt": question.prompt,
                            "correct_answer": question.correct_answer,
                            "accepted_answers": question.accepted_answers,
                            "evidence": question.evidence,
                            "distractor_note": question.distractor_note,
                            "difficulty": question.difficulty,
                            "status": question.status,
                        }
                        for question in questions
                    ],
                }
                for group, questions in source.groups
            ],
        }
    )


def _copy(session: Session, sources: Sequence[_Source]) -> UUID:
    exam_type = sources[0].passage.exam_type
    test = ListeningTest(
        id=uuid4(),
        title=f"Generated {_EXAM_NAMES[exam_type]} Reading Test",
        module="reading",
        exam_type=exam_type,
        status="draft",
        blueprint={
            "sections": {
                str(source.section.section_no): {
                    "groups": [
                        {"type": group.type.value, "count": len(questions)}
                        for group, questions in source.groups
                    ]
                }
                for source in sources
            }
        },
    )
    numbers = count(1)
    copies = [_copied(source, test.id, numbers) for source in sources]
    # The ORM models have no relationships, so flush each level before its children.
    session.add(test)
    session.flush()
    session.add_all(copy.section for copy in copies)
    session.flush()
    session.add_all(group for copy in copies for group, _ in copy.groups)
    session.flush()
    session.add_all(question for copy in copies for question in copy.questions)
    session.flush()
    try:
        ReadingTestContent.model_validate(
            {
                "title": test.title,
                "exam_type": exam_type,
                "sections": [_content(copy) for copy in copies],
            }
        )
    except ValidationError as exc:  # rolls the draft back
        raise AssemblyError(_rule_errors(exc)) from exc
    return test.id


def _copied(source: _Source, test_id: UUID, numbers: Iterator[int]) -> _Source:
    """New rows for one section, with the next question numbers and the same passage."""
    section = Section(
        id=uuid4(),
        test_id=test_id,
        section_no=source.section.section_no,
        passage_id=source.passage.id,
        instructions=source.section.instructions,
    )
    groups = []
    for group, questions in source.groups:
        new_ids = {question.id: uuid4() for question in questions}
        new_group = QuestionGroupRecord(
            id=uuid4(),
            section_id=section.id,
            position=group.position,
            type=group.type,
            instructions=group.instructions,
            word_limit=group.word_limit,
            options=group.options,
            n_correct=group.n_correct,
            allow_reuse=group.allow_reuse,
            image_key=group.image_key,
            template=_with_new_ids(group.template, new_ids),
        )
        copies = [
            QuestionRecord(
                id=new_ids[question.id],
                test_id=test_id,
                group_id=new_group.id,
                number=next(numbers),
                prompt=question.prompt,
                correct_answer=question.correct_answer,
                accepted_answers=question.accepted_answers,
                evidence=question.evidence,
                distractor_note=question.distractor_note,
                difficulty=question.difficulty,
                status=question.status,
                validation=question.validation,
                prompt_versions=question.prompt_versions,
            )
            for question in questions
        ]
        groups.append((new_group, copies))
    return _Source(section, source.passage, groups)


def _with_new_ids(template: str | None, new_ids: Mapping[UUID, UUID]) -> str | None:
    """Point the ``{{Q:<question_id>}}`` placeholders at the copied questions."""
    if template is None:
        return None
    return TEMPLATE_PLACEHOLDER.sub(lambda m: f"{{{{Q:{new_ids[UUID(m[1])]}}}}}", template)
