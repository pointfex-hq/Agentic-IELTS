"""Persist one validated section and its question bank rows atomically."""

from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Protocol, Self
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from listening_core.db.models import (
    GenerationRun,
    ListeningTest,
    Section,
)
from listening_core.db.models import (
    Question as QuestionRecord,
)
from listening_core.db.models import (
    QuestionGroup as QuestionGroupRecord,
)
from listening_core.schemas.question_bank import QuestionGroup

if TYPE_CHECKING:
    from extract_keys_evidence import KeyedGroup
    from plan_section import MAX_GROUPS_PER_SECTION, target_duration_s
    from validate_solver import SectionValidation
else:
    from nodes.extract_keys_evidence import KeyedGroup
    from nodes.plan_section import MAX_GROUPS_PER_SECTION, target_duration_s
    from nodes.validate_solver import SectionValidation


class SaveState(Protocol):
    @property
    def section_no(self) -> int: ...

    @property
    def topic(self) -> str: ...

    @property
    def audio_id(self) -> UUID | None: ...

    @property
    def blueprint_slice(self) -> Sequence[Mapping[str, object]]: ...

    @property
    def validation(self) -> SectionValidation | None: ...

    @property
    def groups(self) -> Sequence[object]: ...

    def model_copy(
        self, *, update: Mapping[str, Any] | None = None, deep: bool = False
    ) -> Self: ...


def save_to_bank[StateT: SaveState](
    state: StateT, *, session_factory: Callable[[], Session], run_id: UUID
) -> StateT:
    """Create a draft test containing this validated section in one transaction.

    The same transaction sets ``generation_runs.test_id``. A run that already has one was
    saved by an earlier attempt whose checkpoint was lost (a crash after the commit), so a
    resumed run skips the insert instead of failing on duplicate keys.
    """
    if state.audio_id is None:
        raise ValueError("save_to_bank needs state.audio_id")
    if not state.topic.strip():
        raise ValueError("save_to_bank needs state.topic")
    validation = state.validation
    if validation is None or not validation.passed:
        raise ValueError("save_to_bank only accepts a passed solver validation")

    groups = []
    for item in state.groups:
        if not isinstance(item, KeyedGroup):
            raise TypeError("save_to_bank needs keyed question groups")
        groups.append(item)
    if not groups or sum(len(item.group.questions) for item in groups) != 10:
        raise ValueError("save_to_bank needs exactly 10 questions")
    if len(groups) > MAX_GROUPS_PER_SECTION:
        raise ValueError(
            f"save_to_bank needs 1-{MAX_GROUPS_PER_SECTION} question groups (R-STR-04), "
            f"got {len(groups)}"
        )
    if any(question.status != "validated" for item in groups for question in item.group.questions):
        raise ValueError("save_to_bank only accepts validated questions")

    section_no = state.section_no
    first_number = (section_no - 1) * 10 + 1
    last_number = section_no * 10
    blueprint = {
        "sections": {
            str(section_no): {
                "target_duration_s": target_duration_s(section_no),
                "groups": list(state.blueprint_slice),
            }
        }
    }

    with session_factory() as session, session.begin():
        run = session.get(GenerationRun, run_id, with_for_update=True)
        if run is None:
            raise LookupError(f"generation run {run_id} does not exist")
        if run.test_id is not None:
            return state.model_copy(update={"status": "validated"})
        test = ListeningTest(
            id=uuid4(),
            title=f"Generated Listening Section {section_no}: {state.topic}",
            status="draft",
            blueprint=blueprint,
        )
        # The ORM models have no relationships, so flush each level before its children:
        # one flush may otherwise insert questions before their groups (FK violation).
        session.add(test)
        session.flush()
        section = Section(
            id=uuid4(),
            test_id=test.id,
            section_no=section_no,
            audio_id=state.audio_id,
            instructions=f"Listen and answer questions {first_number}-{last_number}.",
        )
        session.add(section)
        session.flush()

        question_records: list[QuestionRecord] = []
        for position, keyed in enumerate(groups, start=1):
            group: QuestionGroup = keyed.group
            group_record = QuestionGroupRecord(
                id=group.id,
                section_id=section.id,
                position=position,
                type=group.type,
                instructions=group.instructions,
                word_limit=group.word_limit.model_dump(mode="json") if group.word_limit else None,
                options=[option.model_dump(mode="json") for option in group.options]
                if group.options
                else None,
                n_correct=group.n_correct,
                allow_reuse=group.allow_reuse,
                image_key=group.image_key,
                template=group.template,
            )
            session.add(group_record)
            question_records.extend(
                QuestionRecord(
                    id=question.id,
                    test_id=test.id,
                    group_id=group_record.id,
                    number=question.number,
                    prompt=question.prompt,
                    correct_answer=question.correct_answer,
                    accepted_answers=question.accepted_answers,
                    evidence=question.evidence.model_dump(mode="json"),
                    distractor_note=question.distractor_note,
                    difficulty=question.difficulty,
                    status="validated",
                    validation=keyed.validation.get(question.id),
                    prompt_versions=keyed.prompt_versions,
                )
                for question in group.questions
            )
        session.flush()
        session.add_all(question_records)
        session.flush()
        run.test_id = test.id

    return state.model_copy(update={"status": "validated"})
