"""Insert a one-section local practice fixture in a single transaction."""

from uuid import UUID

from sqlalchemy.orm import Session

from listening_core.db.models import Audio, ListeningTest, Question, QuestionGroup, Section
from listening_core.db.session import database_engine
from listening_core.schemas.question_bank import QuestionType


def seed(session: Session) -> UUID:
    test = ListeningTest(title="Local listening practice", status="published", blueprint={})
    audio = Audio(
        storage_key="fixtures/local.wav",
        duration_s=10,
        source="tts",
        speakers=[],
        qa_status="pending",
    )
    session.add_all([test, audio])
    session.flush()
    section = Section(
        test_id=test.id,
        section_no=1,
        audio_id=audio.id,
        instructions="Listen and fill in each blank.",
    )
    session.add(section)
    session.flush()
    group = QuestionGroup(
        section_id=section.id,
        position=1,
        type=QuestionType.FORM_COMPLETION,
        instructions="Write one word.",
        word_limit={"max_words": 1},
        allow_reuse=False,
    )
    session.add(group)
    session.flush()
    for number, answer in enumerate(("Monday", "Greenwood"), start=1):
        session.add(
            Question(
                test_id=test.id,
                group_id=group.id,
                number=number,
                prompt={"text": ("Day" if number == 1 else "Location")},
                correct_answer=answer,
                accepted_answers=[answer],
                evidence={"start_s": number, "end_s": number + 1, "quote": answer},
                difficulty=1,
                status="approved",
                prompt_versions={},
            )
        )
    session.flush()
    return test.id


if __name__ == "__main__":
    with Session(database_engine()) as db, db.begin():
        print(seed(db))
