"""API tests against real PostgreSQL. Each test runs in one transaction that is rolled back."""

import json
import os
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID, uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi import Header
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app.deps import Cursor, current_user_id, get_db, server_now
from app.errors import ApiError, ErrorCode
from app.main import create_app
from listening_core.schemas.question_bank import is_text_answer
from listening_core.schemas.reading import ReadingTestContent

PRIVATE_KEYS = {
    "correct_answer",
    "accepted_answers",
    "evidence",
    "distractor_note",
    "difficulty",
    "start_char",
    "end_char",
}
READING_FIXTURES = Path(__file__).resolve().parents[3] / "libs/core/tests/fixtures/reading"
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class HttpResponse(Protocol):
    """The parts of a TestClient response the tests read.

    Starlette's TestClient is built on httpx2 when it is installed and on httpx otherwise,
    so tests type responses structurally instead of naming either package's Response.
    """

    @property
    def status_code(self) -> int: ...

    @property
    def text(self) -> str: ...

    @property
    def headers(self) -> Mapping[str, str]: ...

    def json(self) -> Any: ...


@pytest.fixture(scope="session")
def migrated() -> None:
    command.upgrade(Config("apps/api/alembic.ini"), "head")


@pytest.fixture
def conn(migrated: None) -> Iterator[psycopg.Connection[dict[str, Any]]]:
    connection = psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)
    connection.execute("SELECT 1")  # open the outer transaction; requests use savepoints
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


@pytest.fixture
def db(conn: psycopg.Connection[dict[str, Any]]) -> Iterator[Cursor]:
    with conn.cursor() as cursor:
        yield cursor


@dataclass
class Clock:
    """Injectable server clock for time-travel tests."""

    now: datetime

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def clock() -> Clock:
    return Clock(datetime(2026, 1, 15, 9, 0, tzinfo=UTC))


@pytest.fixture
def client(conn: psycopg.Connection[dict[str, Any]], clock: Clock) -> Iterator[TestClient]:
    service = create_app()

    def test_db() -> Iterator[Cursor]:
        with conn.transaction(), conn.cursor() as cursor:  # savepoint per request
            yield cursor

    def test_user(x_user: str | None = Header(default=None)) -> UUID:
        if x_user is None:
            raise ApiError(401, ErrorCode.NOT_AUTHENTICATED)
        return UUID(x_user)

    service.dependency_overrides[get_db] = test_db
    service.dependency_overrides[current_user_id] = test_user
    service.dependency_overrides[server_now] = lambda: clock.now
    with TestClient(service) as test_client:
        yield test_client


def as_user(user_id: UUID) -> dict[str, str]:
    return {"X-User": str(user_id)}


@pytest.fixture
def make_user(db: Cursor) -> Callable[[], UUID]:
    def create() -> UUID:
        db.execute(
            """INSERT INTO users (email, password_hash, display_name, role)
            VALUES (%s, 'fixture', 'Fixture', 'learner') RETURNING id""",
            (f"{uuid4()}@example.test",),
        )
        row = db.fetchone()
        assert row is not None
        return UUID(str(row["id"]))

    return create


@dataclass
class SeededTest:
    id: UUID
    questions: dict[int, list[UUID]] = field(default_factory=dict)  # section_no -> ids
    choice_questions: set[UUID] = field(default_factory=set)
    private_values: set[str] = field(default_factory=set)


@pytest.fixture
def make_test(db: Cursor) -> Callable[..., SeededTest]:
    """Per section: a form_completion group (2 questions) and an mcq_single group (1)."""

    def create(
        *, status: str = "published", sections: int = 4, audio_seconds: float = 60.0
    ) -> SeededTest:
        db.execute(
            "INSERT INTO tests (title, status, blueprint) VALUES (%s, %s, '{}') RETURNING id",
            (f"Fixture {uuid4().hex[:6]}", status),
        )
        test_row = db.fetchone()
        assert test_row is not None
        seeded = SeededTest(UUID(str(test_row["id"])))
        number = 0
        for section_no in range(1, sections + 1):
            db.execute(
                """INSERT INTO audios (storage_key, duration_s, source, speakers, qa_status)
                VALUES (%s, %s, 'tts', '[]', 'pass') RETURNING id""",
                (f"fixtures/{uuid4()}.mp3", audio_seconds),
            )
            audio = db.fetchone()
            assert audio is not None
            db.execute(
                """INSERT INTO sections (test_id, section_no, audio_id, instructions)
                VALUES (%s, %s, %s, %s) RETURNING id""",
                (seeded.id, section_no, audio["id"], f"Section {section_no}"),
            )
            section = db.fetchone()
            assert section is not None
            groups = [
                ("form_completion", {"max_words": 2, "allow_number": True}, None, 2),
                (
                    "mcq_single",
                    None,
                    [{"key": k, "text": f"Option {k}"} for k in "ABC"],
                    1,
                ),
            ]
            ids: list[UUID] = []
            for position, (kind, word_limit, options, count) in enumerate(groups, start=1):
                db.execute(
                    """INSERT INTO question_groups (section_id, position, type, instructions,
                    word_limit, options, allow_reuse)
                    VALUES (%s, %s, %s, 'Answer the questions.', %s, %s, false) RETURNING id""",
                    (
                        section["id"],
                        position,
                        kind,
                        None if word_limit is None else json.dumps(word_limit),
                        None if options is None else json.dumps(options),
                    ),
                )
                group = db.fetchone()
                assert group is not None
                for _ in range(count):
                    number += 1
                    secret = f"Secretanswer{uuid4().hex[:8]}"
                    answer = "B" if options else secret
                    quote = f"Private evidence quote {uuid4().hex[:8]}"
                    note = f"Private distractor note {uuid4().hex[:8]}"
                    db.execute(
                        """INSERT INTO questions (test_id, group_id, number, prompt,
                        correct_answer, accepted_answers, evidence, distractor_note,
                        difficulty, status, prompt_versions)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 3, 'approved', '{}')
                        RETURNING id""",
                        (
                            seeded.id,
                            group["id"],
                            number,
                            json.dumps({"label": f"Question {number}"}),
                            json.dumps(answer),
                            json.dumps([] if options else [secret]),
                            json.dumps({"start_s": 1.0, "end_s": 2.0, "quote": quote}),
                            note,
                        ),
                    )
                    question = db.fetchone()
                    assert question is not None
                    question_id = UUID(str(question["id"]))
                    ids.append(question_id)
                    if options:
                        seeded.choice_questions.add(question_id)
                    else:
                        seeded.private_values.add(secret)
                    seeded.private_values.update({quote, note})
            seeded.questions[section_no] = ids
        return seeded

    return create


@dataclass
class SeededReadingTest(SeededTest):
    answer_key: dict[UUID, str | list[str]] = field(default_factory=dict)
    # A valid but wrong response per question.
    wrong_responses: dict[UUID, dict[str, str]] = field(default_factory=dict)
    # Exact passage slices, so they are private everywhere except in the passage text.
    evidence_quotes: set[str] = field(default_factory=set)


def _reading_content(exam_type: str) -> tuple[ReadingTestContent, set[str]]:
    """The R-04 sample with fresh ids and a traceable secret in every note and accepted list."""
    text = (READING_FIXTURES / f"valid_{exam_type}_test.json").read_text(encoding="utf-8")
    fresh = {old: str(uuid4()) for old in set(_UUID.findall(text))}
    raw = json.loads(_UUID.sub(lambda match: fresh[match.group()], text))
    secrets: set[str] = set()
    for question in (q for s in raw["sections"] for g in s["groups"] for q in g["questions"]):
        question["distractor_note"] = f"Private distractor note {uuid4().hex[:8]}"
        secrets.add(question["distractor_note"])
        if is_text_answer(question["type"]):
            secret = f"Secretanswer{uuid4().hex[:8]}"
            question["accepted_answers"].append(secret)
            secrets.add(secret)
    return ReadingTestContent.model_validate(raw), secrets


def seed_reading_test(db: Cursor, exam_type: str) -> SeededReadingTest:
    """Publish the 40-question R-04 sample test of ``exam_type`` (academic or general)."""
    content, secrets = _reading_content(exam_type)
    db.execute(
        """INSERT INTO tests (title, status, module, exam_type, blueprint)
        VALUES (%s, 'published', 'reading', %s, '{}') RETURNING id""",
        (content.title, exam_type),
    )
    row = db.fetchone()
    assert row is not None
    seeded = SeededReadingTest(UUID(str(row["id"])), private_values=secrets)
    for section in content.sections:
        passage = section.passage.model_dump(mode="json")
        db.execute(
            """INSERT INTO passages (id, exam_type, section_no, title, topic, texts, word_count,
            difficulty, status) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'approved')""",
            (
                passage["id"],
                exam_type,
                section.section_no,
                passage["title"],
                passage["topic"],
                json.dumps(passage["texts"]),
                passage["word_count"],
                passage["difficulty"],
            ),
        )
        db.execute(
            """INSERT INTO sections (test_id, section_no, passage_id, instructions)
            VALUES (%s, %s, %s, %s) RETURNING id""",
            (seeded.id, section.section_no, passage["id"], section.instructions),
        )
        section_row = db.fetchone()
        assert section_row is not None
        ids = seeded.questions.setdefault(section.section_no, [])
        for position, group in enumerate(section.groups, start=1):
            data = group.model_dump(mode="json")
            db.execute(
                """INSERT INTO question_groups (id, section_id, position, type, instructions,
                word_limit, options, n_correct, allow_reuse, image_key, template)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (
                    data["id"],
                    section_row["id"],
                    position,
                    data["type"],
                    data["instructions"],
                    None if data["word_limit"] is None else json.dumps(data["word_limit"]),
                    None if data["options"] is None else json.dumps(data["options"]),
                    data["n_correct"],
                    data["allow_reuse"],
                    data["image_key"],
                    data["template"],
                ),
            )
            for question, q in zip(group.questions, data["questions"], strict=True):
                db.execute(
                    """INSERT INTO questions (id, test_id, group_id, number, prompt,
                    correct_answer, accepted_answers, evidence, distractor_note, difficulty,
                    status, prompt_versions)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'approved', '{}')""",
                    (
                        q["id"],
                        seeded.id,
                        data["id"],
                        q["number"],
                        json.dumps(q["prompt"]),
                        json.dumps(q["correct_answer"]),
                        json.dumps(q["accepted_answers"]),
                        json.dumps(q["evidence"]),
                        q["distractor_note"],
                        q["difficulty"],
                    ),
                )
                ids.append(question.id)
                seeded.answer_key[question.id] = question.correct_answer
                seeded.evidence_quotes.add(q["evidence"]["quote"])
                if is_text_answer(question.type):
                    seeded.wrong_responses[question.id] = {"text": "fixture response"}
                else:
                    seeded.choice_questions.add(question.id)
                    seeded.wrong_responses[question.id] = {
                        "choice": next(
                            option.key
                            for option in group.options or []
                            if option.key not in question.correct_keys()
                        )
                    }
    return seeded


def assert_no_private_data(node: object, private_values: set[str]) -> None:
    """Recursive scan: no private keys anywhere, no private values inside any string."""
    if isinstance(node, dict):
        leaked = PRIVATE_KEYS.intersection(node)
        assert not leaked, f"private keys in response: {leaked}"
        for value in node.values():
            assert_no_private_data(value, private_values)
    elif isinstance(node, list):
        for value in node:
            assert_no_private_data(value, private_values)
    elif isinstance(node, str):
        for secret in private_values:
            assert secret not in node, "private value in response"
