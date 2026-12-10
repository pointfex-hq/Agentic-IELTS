from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from listening_core.db.models import Answer, Attempt, ListeningTest, Question, User
from listening_core.db.session import database_engine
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
