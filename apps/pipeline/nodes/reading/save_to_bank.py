"""Persist one validated Reading section to the bank in one transaction (§R8 step 8, R-23)."""

from collections.abc import Callable
from uuid import UUID, uuid4

from reading_models import ReadingGenerationState
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from validation.reading_rules import Section as RuleSection
from validation.reading_rules import question_count

from listening_core.db.models import GenerationRun, ListeningTest, Section
from listening_core.db.models import Passage as PassageRecord
from listening_core.db.models import Question as QuestionRecord
from listening_core.db.models import QuestionGroup as QuestionGroupRecord
from listening_core.schemas.reading import Passage

from .check_passage import CheckedPassage
from .extract_keys_evidence import KeyedGroup
from .plan_passage import load_reading_blueprint


def save_to_bank(
    state: ReadingGenerationState,
    *,
    session_factory: Callable[[], Session] | None,
    run_id: UUID | None,
) -> ReadingGenerationState:
    """Create a draft test that holds only this section, as the Listening node does.

    The same transaction sets ``generation_runs.test_id``, so a resumed run whose checkpoint
    was lost after the commit skips the insert. A run without a ``generation_runs`` row gets
    one here: a section that was paid for is never refused because of missing bookkeeping.
    """
    if session_factory is None and state.passage is None and not state.groups:
        return state  # `reading section --fake` (R-14) has nothing to save
    if session_factory is None or run_id is None:
        raise ValueError("save_to_bank needs session_factory and run_id")
    passage, groups = _checked(state)
    first, last = _number_range(state)
    saved = state.model_copy(update={"status": "validated"})

    with session_factory() as session, session.begin():
        run = _locked_run(session, state, run_id)
        if run.test_id is not None:
            return saved
        _add_passage(session, passage)
        test = ListeningTest(
            id=uuid4(),
            title=f"Generated Reading Section {state.section_no}: {passage.topic}",
            module="reading",
            exam_type=state.exam_type,
            status="draft",
            blueprint={"sections": {str(state.section_no): {"groups": state.blueprint_slice}}},
        )
        # The ORM models have no relationships, so flush each level before its children.
        session.add(test)
        session.flush()
        section = Section(
            id=uuid4(),
            test_id=test.id,
            section_no=state.section_no,
            passage_id=passage.id,
            instructions=f"Read the text and answer questions {first}-{last}."
            if len(passage.texts) == 1
            else f"Read the texts and answer questions {first}-{last}.",
        )
        session.add(section)
        session.flush()
        _add_groups(session, groups, section, first)
        run.module = "reading"
        run.test_id = test.id
        run.topic = passage.topic
        run.status = "validated"
        run.retries = state.retry_count
        run.state = saved.model_dump(mode="json", serialize_as_any=True)
    return saved


def _checked(state: ReadingGenerationState) -> tuple[Passage, list[KeyedGroup]]:
    """The section's content, or an error that names what the earlier steps left out."""
    if not isinstance(state.passage, CheckedPassage):
        raise ValueError("save_to_bank needs a checked passage")
    if (state.passage.exam_type, state.passage.section_no) != (state.exam_type, state.section_no):
        raise ValueError("save_to_bank needs a passage of the same exam type and section")
    if state.validation is None or not state.validation.passed:
        raise ValueError("save_to_bank only accepts a passed solver validation")
    groups = [group for group in state.groups if isinstance(group, KeyedGroup)]
    if len(groups) != len(state.groups):
        raise TypeError("save_to_bank needs keyed question groups")
    if any(question.status != "validated" for group in groups for question in group.questions):
        raise ValueError("save_to_bank only accepts validated questions")
    rules = RuleSection(state.exam_type, state.section_no, state.passage.texts, groups)
    if errors := question_count(rules):
        raise ValueError("; ".join(errors))
    return state.passage, groups


def _number_range(state: ReadingGenerationState) -> tuple[int, int]:
    """The numbers this section has in a full test, from the blueprint (13/13/14)."""
    sections = load_reading_blueprint()[state.exam_type]
    counts = [sum(g["count"] for g in sections[str(n)]["groups"]) for n in (1, 2, 3)]
    first = 1 + sum(counts[: state.section_no - 1])
    return first, first + counts[state.section_no - 1] - 1


def _locked_run(session: Session, state: ReadingGenerationState, run_id: UUID) -> GenerationRun:
    session.execute(
        insert(GenerationRun)
        .values(
            id=run_id,
            module="reading",
            section_no=state.section_no,
            topic=state.topic,
            state={},
            status="running",
            retries=0,
            cost_usd=state.cost_usd,
        )
        .on_conflict_do_nothing(index_elements=[GenerationRun.id])
    )
    return session.get_one(GenerationRun, run_id, with_for_update=True)


def _add_passage(session: Session, passage: Passage) -> None:
    """Insert the passage. Its ID comes from its content, so an equal ID is the same text."""
    if session.get(PassageRecord, passage.id, with_for_update=True) is not None:
        used = session.scalar(select(Section.id).where(Section.passage_id == passage.id).limit(1))
        if used is not None:
            raise ValueError(f"passage {passage.id} is already in the bank as section {used}")
        return  # left behind by a deleted draft test
    session.add(
        PassageRecord(
            **passage.model_dump(mode="json", exclude={"id", "prompt_version"}),
            id=passage.id,
            status="validated",
        )
    )
    session.flush()


def _add_groups(
    session: Session, groups: list[KeyedGroup], section: Section, first_number: int
) -> None:
    number = first_number
    questions: list[QuestionRecord] = []
    for position, group in enumerate(groups, start=1):
        data = group.model_dump(mode="json")
        session.add(
            QuestionGroupRecord(
                id=group.id,
                section_id=section.id,
                position=position,
                type=group.type,
                instructions=group.instructions,
                word_limit=data["word_limit"],
                options=data["options"],
                n_correct=group.n_correct,
                allow_reuse=group.allow_reuse,
                image_key=group.image_key,
                template=group.template,
            )
        )
        for question in group.questions:
            questions.append(
                QuestionRecord(
                    id=question.id,
                    test_id=section.test_id,
                    group_id=group.id,
                    number=number,
                    prompt=question.prompt,
                    correct_answer=question.correct_answer,
                    accepted_answers=question.accepted_answers,
                    evidence=question.evidence.model_dump(mode="json"),
                    distractor_note=question.distractor_note,
                    difficulty=question.difficulty,
                    status="validated",
                    validation=group.validation.get(question.id),
                    prompt_versions=group.prompt_versions,
                )
            )
            number += 1
    session.flush()
    session.add_all(questions)
    session.flush()
