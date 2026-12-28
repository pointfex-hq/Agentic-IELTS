"""Seed repeatable Listening and Reading fixtures in a local E2E database."""

import os
import wave
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy.orm import Session

from listening_core.audio_store import LocalAudioStore
from listening_core.db.models import (
    Audio,
    ListeningTest,
    Passage,
    Question,
    QuestionGroup,
    Section,
)
from listening_core.db.session import database_engine
from listening_core.schemas.question_bank import QuestionType
from listening_core.schemas.reading import ReadingTestContent

TITLE = "Playwright Listening fixture"
TEST_ID = uuid5(NAMESPACE_URL, "agentic-ielts/e2e/listening")
DURATION_S = 5
ANSWERS = ("Monday", "bridge", "museum", "orchard")

READING_TITLE = "Playwright Reading fixture"
READING_TEST_ID = uuid5(NAMESPACE_URL, "agentic-ielts/e2e/reading")
READING_FIXTURE = (
    Path(__file__).parents[1] / "libs/core/tests/fixtures/reading/valid_academic_test.json"
)


def fixture_id(name: str, number: int) -> UUID:
    return uuid5(TEST_ID, f"{name}/{number}")


def silent_wav() -> bytes:
    rate = 16_000
    buffer = BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        output.writeframes(bytes(rate * DURATION_S * 2))
    return buffer.getvalue()


def seed(db: Session, store: LocalAudioStore) -> UUID:
    db.merge(ListeningTest(id=TEST_ID, title=TITLE, status="published", blueprint={}))
    db.flush()
    audio_bytes = silent_wav()
    for number, answer in enumerate(ANSWERS, start=1):
        audio_id = fixture_id("audio", number)
        section_id = fixture_id("section", number)
        group_id = fixture_id("group", number)
        key = f"fixtures/e2e/{audio_id}.wav"
        store.put(key, audio_bytes, "audio/wav")
        db.merge(
            Audio(
                id=audio_id,
                storage_key=key,
                duration_s=DURATION_S,
                source="tts",
                speakers=[],
                qa_status="pass",
            )
        )
        db.flush()
        db.merge(
            Section(
                id=section_id,
                test_id=TEST_ID,
                section_no=number,
                audio_id=audio_id,
                instructions="Write one word.",
            )
        )
        db.flush()
        db.merge(
            QuestionGroup(
                id=group_id,
                section_id=section_id,
                position=1,
                type=QuestionType.SHORT_ANSWER,
                instructions="Write one word.",
                word_limit={"max_words": 1},
                allow_reuse=False,
            )
        )
        db.flush()
        db.merge(
            Question(
                id=fixture_id("question", number),
                test_id=TEST_ID,
                group_id=group_id,
                number=number,
                prompt={"label": f"Fixture answer {number}"},
                correct_answer=answer,
                accepted_answers=[answer],
                evidence={"start_s": 0, "end_s": 1, "quote": answer},
                difficulty=1,
                status="approved",
                prompt_versions={},
            )
        )
    db.flush()
    return TEST_ID


def without_nulls(data: dict[str, Any]) -> dict[str, Any]:
    """Leave empty columns out: an explicit None in a JSONB column is stored as JSON null."""
    return {key: value for key, value in data.items() if value is not None}


def seed_reading(db: Session) -> UUID:
    """Publish the 40-question Academic sample (R-04). The fixture ids are stable."""
    content = ReadingTestContent.model_validate_json(READING_FIXTURE.read_bytes())
    db.merge(
        ListeningTest(
            id=READING_TEST_ID,
            title=READING_TITLE,
            status="published",
            module="reading",
            exam_type=content.exam_type,
            blueprint={},
        )
    )
    for section in content.sections:
        section_id = uuid5(READING_TEST_ID, f"section/{section.section_no}")
        db.merge(
            Passage(
                **without_nulls(section.passage.model_dump(mode="json", exclude={"id"})),
                id=section.passage.id,
                status="approved",
            )
        )
        db.flush()
        db.merge(
            Section(
                id=section_id,
                test_id=READING_TEST_ID,
                section_no=section.section_no,
                passage_id=section.passage.id,
                instructions=section.instructions,
            )
        )
        db.flush()
        for position, group in enumerate(section.groups, start=1):
            group_data = group.model_dump(mode="json", exclude={"id", "type", "questions"})
            db.merge(
                QuestionGroup(
                    **without_nulls(group_data),
                    id=group.id,
                    section_id=section_id,
                    position=position,
                    type=group.type,
                )
            )
            db.flush()
            for question in group.questions:
                question_data = question.model_dump(mode="json", exclude={"id", "type", "status"})
                db.merge(
                    Question(
                        **without_nulls(question_data),
                        id=question.id,
                        test_id=READING_TEST_ID,
                        group_id=group.id,
                        status="approved",
                        prompt_versions={},
                    )
                )
    db.flush()
    return READING_TEST_ID


if __name__ == "__main__":
    engine = database_engine()
    if engine.url.host not in {"localhost", "127.0.0.1", "::1"}:
        raise SystemExit("The E2E seed requires a loopback PostgreSQL database.")
    if os.environ.get("AUDIO_STORE", "local").strip().lower() not in {"", "local"}:
        raise SystemExit("The E2E seed requires local audio storage.")
    with Session(engine) as session, session.begin():
        test_ids = seed(session, LocalAudioStore()), seed_reading(session)
    print(*test_ids, sep="\n")
