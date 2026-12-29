"""Assemble four validated section records into one draft Listening test."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from listening_core.db.models import (
    ListeningTest,
    Section,
)
from listening_core.db.models import (
    Question as QuestionRecord,
)
from listening_core.db.models import (
    QuestionGroup as QuestionGroupRecord,
)
from listening_core.schemas.question_bank import TEMPLATE_PLACEHOLDER

if TYPE_CHECKING:
    from plan_section import section_blueprint
else:
    from nodes.plan_section import section_blueprint


# Validated by the pipeline, or already approved by a reviewer (§5 question status).
ASSEMBLABLE_STATUSES = frozenset({"validated", "approved"})


@dataclass(frozen=True)
class AssemblyQuestion:
    id: UUID
    number: int
    status: str


@dataclass(frozen=True)
class AssemblyGroup:
    id: UUID
    position: int
    questions: tuple[AssemblyQuestion, ...]


@dataclass(frozen=True)
class AssemblySection:
    id: UUID
    section_no: int
    audio_id: UUID
    instructions: str
    groups: tuple[AssemblyGroup, ...]


def assign_question_numbers(sections: Sequence[AssemblySection]) -> dict[UUID, int]:
    """Validate four sections and map each source question to its final 1-40 number."""
    if len(sections) < 4:
        raise ValueError("assemble requires four sections")
    if len(sections) != 4:
        raise ValueError("assemble requires exactly four sections")
    if len({section.id for section in sections}) != 4:
        raise ValueError("assemble requires four distinct sections")
    ordered = sorted(sections, key=lambda section: section.section_no)
    if [section.section_no for section in ordered] != [1, 2, 3, 4]:
        raise ValueError("assemble requires one section numbered 1 through 4")

    numbered: dict[UUID, int] = {}
    for section in ordered:
        groups = sorted(section.groups, key=lambda group: group.position)
        if not 1 <= len(groups) <= 4:
            raise ValueError(f"section {section.section_no} must contain 1-4 groups")
        questions = [
            question
            for group in groups
            for question in sorted(group.questions, key=lambda item: item.number)
        ]
        if len(questions) != 10:
            raise ValueError(f"section {section.section_no} must contain exactly 10 questions")
        if any(question.status not in ASSEMBLABLE_STATUSES for question in questions):
            raise ValueError(
                f"section {section.section_no} contains draft or rejected questions; "
                "only validated or approved questions can be assembled"
            )
        first = (section.section_no - 1) * 10 + 1
        for offset, question in enumerate(questions):
            if question.id in numbered:
                raise ValueError("source question IDs must be unique")
            numbered[question.id] = first + offset
    return numbered


def _assemble_section_data(session: Session, sections: Sequence[Section]) -> list[AssemblySection]:
    result: list[AssemblySection] = []
    for section in sections:
        group_rows = session.scalars(
            select(QuestionGroupRecord)
            .where(QuestionGroupRecord.section_id == section.id)
            .order_by(QuestionGroupRecord.position)
        ).all()
        groups: list[AssemblyGroup] = []
        for group in group_rows:
            question_rows = session.scalars(
                select(QuestionRecord)
                .where(QuestionRecord.group_id == group.id)
                .order_by(QuestionRecord.number)
            ).all()
            groups.append(
                AssemblyGroup(
                    id=group.id,
                    position=group.position,
                    questions=tuple(
                        AssemblyQuestion(
                            id=question.id,
                            number=question.number,
                            status=question.status,
                        )
                        for question in question_rows
                    ),
                )
            )
        if section.audio_id is None:
            raise ValueError(f"Listening section {section.id} has no audio_id")
        result.append(
            AssemblySection(
                id=section.id,
                section_no=section.section_no,
                audio_id=section.audio_id,
                instructions=section.instructions,
                groups=tuple(groups),
            )
        )
    return result


def _copy_template(template: str | None, new_ids: Mapping[UUID, UUID]) -> str | None:
    """Keep the template text and point each gap at its copy in the same group."""
    if template is None:
        return None
    try:
        return TEMPLATE_PLACEHOLDER.sub(lambda m: f"{{{{Q:{new_ids[UUID(m[1])]}}}}}", template)
    except (ValueError, KeyError) as exc:
        raise ValueError(
            "[template_placeholder_ref] gap does not reference a question in this group"
        ) from exc


def assemble_sections(session_factory: Callable[[], Session], section_ids: Sequence[UUID]) -> UUID:
    """Copy the selected validated sections into a new draft test, atomically."""
    if len(section_ids) < 4:
        raise ValueError("assemble requires four sections")
    if len(section_ids) != 4:
        raise ValueError("assemble requires exactly four sections")
    if len(set(section_ids)) != 4:
        raise ValueError("assemble requires four distinct section IDs")

    with session_factory() as session, session.begin():
        sections = list(session.scalars(select(Section).where(Section.id.in_(section_ids))).all())
        if len(sections) != 4:
            raise ValueError("one or more section IDs do not exist")
        sections_by_id = {section.id: section for section in sections}
        ordered_sections = sorted(sections, key=lambda section: section.section_no)
        source_data = _assemble_section_data(session, ordered_sections)
        numbers = assign_question_numbers(source_data)

        section_id_map = {section.id: uuid4() for section in ordered_sections}
        group_rows = session.scalars(
            select(QuestionGroupRecord)
            .where(QuestionGroupRecord.section_id.in_(section_id_map))
            .order_by(QuestionGroupRecord.position)
        ).all()
        group_id_map = {group.id: uuid4() for group in group_rows}
        question_rows = session.scalars(
            select(QuestionRecord)
            .where(QuestionRecord.group_id.in_(group_id_map))
            .order_by(QuestionRecord.number)
        ).all()

        # Scope the ID map to each group so a gap cannot point into another group.
        question_ids: dict[UUID, dict[UUID, UUID]] = {group.id: {} for group in group_rows}
        for question in question_rows:
            question_ids[question.group_id][question.id] = uuid4()

        blueprint_sections: dict[str, Any] = {}
        for section in ordered_sections:
            groups = [group for group in group_rows if group.section_id == section.id]
            defaults = section_blueprint(section.section_no)
            blueprint_sections[str(section.section_no)] = {
                "target_duration_s": defaults["target_duration_s"],
                "groups": [
                    {
                        "type": group.type.value,
                        "count": len(question_ids[group.id]),
                    }
                    for group in groups
                ],
            }

        test = ListeningTest(
            id=uuid4(),
            title="Generated Listening Test",
            status="draft",
            blueprint={"sections": blueprint_sections},
        )
        # The ORM models have no relationships, so flush each level before its children:
        # one flush may otherwise insert questions before their groups (FK violation).
        session.add(test)
        session.flush()
        for section in ordered_sections:
            new_section_id = section_id_map[section.id]
            session.add(
                Section(
                    id=new_section_id,
                    test_id=test.id,
                    section_no=section.section_no,
                    audio_id=section.audio_id,
                    instructions=section.instructions,
                )
            )
        session.flush()
        for group in group_rows:
            source_section = sections_by_id[group.section_id]
            session.add(
                QuestionGroupRecord(
                    id=group_id_map[group.id],
                    section_id=section_id_map[source_section.id],
                    position=group.position,
                    type=group.type,
                    instructions=group.instructions,
                    word_limit=group.word_limit,
                    options=group.options,
                    n_correct=group.n_correct,
                    allow_reuse=group.allow_reuse,
                    image_key=group.image_key,
                    template=_copy_template(group.template, question_ids[group.id]),
                )
            )
        session.flush()
        for question in question_rows:
            session.add(
                QuestionRecord(
                    id=question_ids[question.group_id][question.id],
                    test_id=test.id,
                    group_id=group_id_map[question.group_id],
                    number=numbers[question.id],
                    prompt=question.prompt,
                    correct_answer=question.correct_answer,
                    accepted_answers=question.accepted_answers,
                    evidence=question.evidence,
                    distractor_note=question.distractor_note,
                    difficulty=question.difficulty,
                    status=question.status,
                    validation=question.validation,
                    prompt_versions=question.prompt_versions,
                    reject_reason=question.reject_reason,
                )
            )
        session.flush()
        return test.id
