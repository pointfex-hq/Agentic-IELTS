from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from listening_core.db.models import (
    Answer,
    Attempt,
    AttemptSection,
    Audio,
    ListeningTest,
    Passage,
    ProcessedAttempt,
    Question,
    QuestionGroup,
    Section,
    User,
    UserErrorStats,
    UserTypeStats,
)
from listening_core.db.session import database_engine
from listening_core.schemas.question_bank import QuestionType
from scripts.seed_minimal import seed


@pytest.fixture
def db() -> Iterator[Session]:
    command.upgrade(Config("apps/api/alembic.ini"), "head")
    with Session(database_engine()) as session:
        yield session
        session.rollback()


def test_unique_question_number_and_content_cascade(db: Session) -> None:
    test_id = seed(db)
    questions = list(db.scalars(select(Question).where(Question.test_id == test_id)))
    with pytest.raises(IntegrityError), db.begin_nested():
        questions[1].number = questions[0].number
        db.flush()
    db.execute(delete(ListeningTest).where(ListeningTest.id == test_id))
    assert db.scalar(select(Question.id).where(Question.test_id == test_id)) is None


def test_duplicate_answer_is_rejected(db: Session) -> None:
    test_id = seed(db)
    user = User(
        email=f"{uuid4()}@example.test",
        password_hash="fixture",
        display_name="Fixture",
        role="learner",
    )
    db.add(user)
    db.flush()
    now = datetime.now(UTC)
    attempt = Attempt(
        user_id=user.id,
        test_id=test_id,
        mode="practice",
        section_nos=[1],
        status="in_progress",
        started_at=now,
    )
    db.add(attempt)
    db.flush()
    question_id = db.scalars(select(Question.id).where(Question.test_id == test_id)).first()
    with pytest.raises(IntegrityError), db.begin_nested():
        for _ in range(2):
            db.add(
                Answer(
                    attempt_id=attempt.id,
                    question_id=question_id,
                    response={"text": "x"},
                    saved_at=now,
                )
            )
        db.flush()


def _attempt_with_answer(db: Session) -> tuple[User, Attempt, Question]:
    test_id = seed(db)
    user = User(
        email=f"{uuid4()}@example.test",
        password_hash="fixture",
        display_name="Fixture",
        role="learner",
    )
    db.add(user)
    db.flush()
    now = datetime.now(UTC)
    attempt = Attempt(
        user_id=user.id,
        test_id=test_id,
        mode="practice",
        section_nos=[1],
        status="in_progress",
        started_at=now,
    )
    db.add(attempt)
    db.flush()
    question = db.scalars(select(Question).where(Question.test_id == test_id)).first()
    assert question is not None
    db.add(Answer(attempt_id=attempt.id, question_id=question.id, response={}, saved_at=now))
    db.add(AttemptSection(attempt_id=attempt.id, section_no=1, audio_play_count=0))
    db.add(ProcessedAttempt(attempt_id=attempt.id))
    db.flush()
    return user, attempt, question


def test_deleting_attempt_cascades_to_its_rows(db: Session) -> None:
    _, attempt, _ = _attempt_with_answer(db)
    db.execute(delete(Attempt).where(Attempt.id == attempt.id))
    for model in (Answer, AttemptSection, ProcessedAttempt):
        assert db.scalar(select(model).where(model.attempt_id == attempt.id)) is None


def test_deleting_user_cascades_to_attempts(db: Session) -> None:
    user, attempt, _ = _attempt_with_answer(db)
    db.execute(delete(User).where(User.id == user.id))
    assert db.scalar(select(Attempt.id).where(Attempt.id == attempt.id)) is None
    assert db.scalar(select(Answer.id).where(Answer.attempt_id == attempt.id)) is None


def test_answered_question_and_attempted_test_are_protected(db: Session) -> None:
    _, attempt, question = _attempt_with_answer(db)
    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(delete(Question).where(Question.id == question.id))
    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(delete(ListeningTest).where(ListeningTest.id == attempt.test_id))


def test_reading_test_module_and_exam_type_constraints(db: Session) -> None:
    # Reading test without exam_type is rejected.
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            ListeningTest(
                title="Bad Reading",
                status="draft",
                blueprint={},
                module="reading",
                exam_type=None,
            )
        )
        db.flush()

    # Listening test with exam_type is rejected.
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            ListeningTest(
                title="Bad Listening",
                status="draft",
                blueprint={},
                module="listening",
                exam_type="academic",
            )
        )
        db.flush()

    # Valid reading tests (academic & general) succeed.
    for exam_type in ("academic", "general"):
        db.add(
            ListeningTest(
                title=f"Reading {exam_type}",
                status="draft",
                blueprint={},
                module="reading",
                exam_type=exam_type,
            )
        )
    db.flush()


def test_section_cannot_have_both_audio_and_passage(db: Session) -> None:
    reading_test = ListeningTest(
        title="Reading Academic",
        status="draft",
        blueprint={},
        module="reading",
        exam_type="academic",
    )
    audio = Audio(
        storage_key=f"fixtures/{uuid4()}.mp3",
        duration_s=60.0,
        source="tts",
        speakers=[],
        qa_status="pass",
    )
    passage = Passage(
        exam_type="academic",
        section_no=1,
        title="Coastal Wetlands",
        topic="ecology",
        texts=[{"heading": None, "paragraphs": [{"label": "A", "text": "Paragraph A."}]}],
        word_count=750,
        difficulty=3,
        glossary=None,
        status="draft",
    )
    db.add_all([reading_test, audio, passage])
    db.flush()

    # Section with both audio_id and passage_id is rejected.
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            Section(
                test_id=reading_test.id,
                section_no=1,
                audio_id=audio.id,
                passage_id=passage.id,
                instructions="Read the passage.",
            )
        )
        db.flush()

    # Section with passage_id only succeeds.
    db.add(
        Section(
            test_id=reading_test.id,
            section_no=1,
            audio_id=None,
            passage_id=passage.id,
            instructions="Read the passage.",
        )
    )
    db.flush()


def test_passage_range_constraints(db: Session) -> None:
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            Passage(
                exam_type="academic",
                section_no=4,
                title="Too high section",
                topic="history",
                texts=[],
                word_count=700,
                difficulty=3,
                status="draft",
            )
        )
        db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            Passage(
                exam_type="general",
                section_no=1,
                title="Bad difficulty",
                topic="work",
                texts=[],
                word_count=650,
                difficulty=6,
                status="draft",
            )
        )
        db.flush()


def test_stats_unique_keys_are_scoped_per_module(db: Session) -> None:
    user = User(
        email=f"{uuid4()}@example.test",
        password_hash="fixture",
        display_name="Stats User",
        role="learner",
    )
    db.add(user)
    db.flush()

    # Same (user_id, question_type) across listening and reading is accepted.
    db.add_all(
        [
            UserTypeStats(
                user_id=user.id,
                question_type=QuestionType.MCQ_SINGLE,
                attempted=5,
                correct=4,
                module="listening",
            ),
            UserTypeStats(
                user_id=user.id,
                question_type=QuestionType.MCQ_SINGLE,
                attempted=6,
                correct=5,
                module="reading",
            ),
        ]
    )
    db.flush()

    # Duplicate (user_id, question_type, module) is rejected.
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            UserTypeStats(
                user_id=user.id,
                question_type=QuestionType.MCQ_SINGLE,
                attempted=1,
                correct=1,
                module="reading",
            )
        )
        db.flush()

    # Same (user_id, error_tag) across listening and reading is accepted.
    db.add_all(
        [
            UserErrorStats(user_id=user.id, error_tag="spelling", count=2, module="listening"),
            UserErrorStats(user_id=user.id, error_tag="spelling", count=3, module="reading"),
        ]
    )
    db.flush()

    # Duplicate (user_id, error_tag, module) is rejected.
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(UserErrorStats(user_id=user.id, error_tag="spelling", count=1, module="reading"))
        db.flush()


def test_all_reading_question_types_can_be_inserted(db: Session) -> None:
    """Migration 0004 extends PostgreSQL enum `question_type` with all 8 Reading types (§R2)."""
    reading_types = [
        QuestionType.TRUE_FALSE_NOT_GIVEN,
        QuestionType.YES_NO_NOT_GIVEN,
        QuestionType.MATCHING_HEADINGS,
        QuestionType.MATCHING_INFORMATION,
        QuestionType.MATCHING_FEATURES,
        QuestionType.MATCHING_SENTENCE_ENDINGS,
        QuestionType.SUMMARY_COMPLETION_BANK,
        QuestionType.DIAGRAM_LABEL_COMPLETION,
    ]
    reading_test = ListeningTest(
        title="Reading Types Test",
        status="draft",
        blueprint={},
        module="reading",
        exam_type="academic",
    )
    passage = Passage(
        exam_type="academic",
        section_no=1,
        title="All Types Passage",
        topic="science",
        texts=[{"heading": None, "paragraphs": [{"label": "A", "text": "Paragraph A."}]}],
        word_count=800,
        difficulty=3,
        status="draft",
    )
    db.add_all([reading_test, passage])
    db.flush()

    section = Section(
        test_id=reading_test.id,
        section_no=1,
        audio_id=None,
        passage_id=passage.id,
        instructions="Read the passage.",
    )
    db.add(section)
    db.flush()

    for pos, qtype in enumerate(reading_types, start=1):
        db.add(
            QuestionGroup(
                section_id=section.id,
                position=pos,
                type=qtype,
                instructions=f"Group {pos}",
                allow_reuse=False,
            )
        )
    db.flush()

    stored = list(
        db.scalars(
            select(QuestionGroup.type)
            .where(QuestionGroup.section_id == section.id)
            .order_by(QuestionGroup.position)
        )
    )
    assert stored == reading_types
