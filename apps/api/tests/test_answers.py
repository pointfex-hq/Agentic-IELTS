import json
from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.deps import Cursor
from app.services.answers import normalize_response
from listening_core.schemas.answers import ChoiceAnswer, TextAnswer
from listening_core.schemas.question_bank import QuestionType, is_text_answer

from .conftest import Clock, SeededTest, as_user

MakeTest = Callable[..., SeededTest]
MakeUser = Callable[[], UUID]


@pytest.mark.parametrize("kind", list(QuestionType))
def test_payload_must_fit_the_question_type(kind: QuestionType) -> None:
    if is_text_answer(kind):
        assert normalize_response(kind, set(), TextAnswer(text="  Green wood ")) == {
            "text": "Green wood"
        }
        assert normalize_response(kind, set(), TextAnswer(text="   ")) == {"text": ""}
        for bad in (TextAnswer(text="a\nb"), TextAnswer(text="a\x00"), ChoiceAnswer(choice="A")):
            with pytest.raises(ValueError):
                normalize_response(kind, {"A"}, bad)
    else:
        assert normalize_response(kind, {"A", "B"}, ChoiceAnswer(choice="A")) == {"choice": "A"}
        assert normalize_response(kind, {"A", "B"}, ChoiceAnswer(choice="")) == {"choice": ""}
        for bad in (ChoiceAnswer(choice="Z"), ChoiceAnswer(choice=" "), TextAnswer(text="A")):
            with pytest.raises(ValueError):
                normalize_response(kind, {"A", "B"}, bad)


class Session:
    def __init__(self, client: TestClient, test: SeededTest, user: UUID, mode: str) -> None:
        self.client, self.test, self.headers = client, test, as_user(user)
        response = client.post(
            "/api/v1/attempts", json={"test_id": str(test.id), "mode": mode}, headers=self.headers
        )
        self.id = response.json()["id"]

    def start(self, section: int) -> None:
        url = f"/api/v1/attempts/{self.id}/sections/{section}/start"
        assert self.client.post(url, headers=self.headers).status_code == 200

    def batch(self, *items: tuple[UUID, dict[str, str]]) -> Any:
        body = {"answers": [{"question_id": str(q), "response": r} for q, r in items]}
        return self.client.put(
            f"/api/v1/attempts/{self.id}/answers", json=body, headers=self.headers
        )

    def one(self, question: UUID, response: dict[str, str]) -> Any:
        return self.client.put(
            f"/api/v1/attempts/{self.id}/answers/{question}",
            json={"response": response},
            headers=self.headers,
        )

    def saved(self) -> dict[str, Any]:
        state = self.client.get(f"/api/v1/attempts/{self.id}", headers=self.headers).json()
        return {a["question_id"]: a["response"] for a in state["answers"]}


@pytest.fixture
def practice(client: TestClient, make_test: MakeTest, make_user: MakeUser) -> Session:
    return Session(client, make_test(), make_user(), "practice")


def text_and_choice(test: SeededTest, section: int = 1) -> tuple[UUID, UUID]:
    ids = test.questions[section]
    text = next(q for q in ids if q not in test.choice_questions)
    choice = next(q for q in ids if q in test.choice_questions)
    return text, choice


def test_save_and_resume(practice: Session) -> None:
    text, choice = text_and_choice(practice.test)
    response = practice.batch((text, {"text": " Greenwood "}), (choice, {"choice": "C"}))
    assert response.status_code == 200
    assert {r["question_id"] for r in response.json()} == {str(text), str(choice)}
    assert all(r["saved_at"] for r in response.json())
    assert practice.saved() == {str(text): {"text": "Greenwood"}, str(choice): {"choice": "C"}}
    cleared = practice.one(text, {"text": ""})
    assert cleared.status_code == 200
    assert practice.saved()[str(text)] == {"text": ""}
    cleared = practice.one(choice, {"choice": ""})
    assert cleared.status_code == 200
    assert practice.saved()[str(choice)] == {"choice": ""}


def test_identical_retry_keeps_saved_at(practice: Session, clock: Clock) -> None:
    text, _ = text_and_choice(practice.test)
    first = practice.one(text, {"text": "Monday"}).json()
    clock.advance(10)
    again = practice.one(text, {"text": "Monday"}).json()
    assert again == first
    clock.advance(10)
    changed = practice.one(text, {"text": "Tuesday"}).json()
    assert changed["saved_at"] > first["saved_at"]


def test_batch_is_all_or_nothing_with_per_item_errors(practice: Session) -> None:
    text, choice = text_and_choice(practice.test)
    foreign = uuid4()
    response = practice.batch(
        (text, {"text": "Fine"}),
        (choice, {"choice": "Z"}),
        (foreign, {"text": "x"}),
        (text, {"text": "duplicate"}),
    )
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "invalid_answer_payload"
    assert error["items"] == [
        {"question_id": str(choice), "code": "invalid_answer_payload"},
        {"question_id": str(foreign), "code": "invalid_answer_payload"},
        {"question_id": str(text), "code": "invalid_answer_payload"},
    ]
    assert practice.saved() == {}


def test_question_from_another_section_or_test_is_rejected(
    client: TestClient, make_test: MakeTest, make_user: MakeUser
) -> None:
    test, other_test, user = make_test(), make_test(), make_user()
    response = client.post(
        "/api/v1/attempts",
        json={"test_id": str(test.id), "mode": "practice", "section_nos": [1]},
        headers=as_user(user),
    )
    attempt = response.json()["id"]
    for question in (test.questions[2][0], other_test.questions[1][0]):
        rejected = client.put(
            f"/api/v1/attempts/{attempt}/answers/{question}",
            json={"response": {"text": "x"}},
            headers=as_user(user),
        )
        assert rejected.status_code == 422
        assert rejected.json()["error"]["items"][0]["question_id"] == str(question)


def test_limits_and_wrong_shapes(practice: Session) -> None:
    text, choice = text_and_choice(practice.test)
    assert practice.one(text, {"text": "a" * 201}).status_code == 422
    assert practice.one(text, {"text": "a" * 200}).status_code == 200
    assert practice.one(choice, {"text": "B"}).status_code == 422
    assert practice.one(text, {"choice": "B"}).status_code == 422
    too_many = [(text, {"text": "x"})] * 41
    assert practice.batch(*too_many).status_code == 422
    assert practice.batch().status_code == 422


def test_submitted_attempt_is_read_only(practice: Session, db: Cursor) -> None:
    text, _ = text_and_choice(practice.test)
    db.execute("UPDATE attempts SET status = 'submitted' WHERE id = %s", (practice.id,))
    response = practice.one(text, {"text": "late"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "attempt_already_submitted"


def test_owner_only(practice: Session, client: TestClient, make_user: MakeUser) -> None:
    text, _ = text_and_choice(practice.test)
    response = client.put(
        f"/api/v1/attempts/{practice.id}/answers/{text}",
        json={"response": {"text": "x"}},
        headers=as_user(make_user()),
    )
    assert response.status_code == 403


def test_exam_edits_follow_the_server_clock(
    client: TestClient, make_test: MakeTest, make_user: MakeUser, clock: Clock
) -> None:
    test = make_test(audio_seconds=60)
    exam = Session(client, test, make_user(), "exam")
    first, _ = text_and_choice(test, 1)
    later, _ = text_and_choice(test, 2)

    not_reached = exam.one(first, {"text": "x"})
    assert not_reached.status_code == 409
    assert not_reached.json()["error"]["code"] == "answer_not_editable"

    exam.start(1)
    assert exam.one(first, {"text": "x"}).status_code == 200
    assert exam.one(later, {"text": "x"}).status_code == 409
    for section in (2, 3, 4):
        clock.advance(90)
        exam.start(section)
    # Section 4 deadline = its start + 90 s; then the 120 s review window.
    clock.advance(90 + 120 - 1)
    assert exam.one(first, {"text": "reviewed"}).status_code == 200
    clock.advance(1)
    locked = exam.one(first, {"text": "too late"})
    assert locked.status_code == 409
    assert exam.saved()[str(first)] == {"text": "reviewed"}


def _seed_reading_test(db: Cursor) -> SeededTest:
    db.execute(
        """INSERT INTO tests (title, status, module, exam_type, blueprint)
        VALUES (%s, 'published', 'reading', 'academic', '{}') RETURNING id""",
        (f"Reading Answers {uuid4().hex[:6]}",),
    )
    test_row = db.fetchone()
    assert test_row is not None
    seeded = SeededTest(UUID(str(test_row["id"])))
    for section_no in (1, 2, 3):
        texts = [
            {"heading": None, "paragraphs": [{"label": "A", "text": "Sample paragraph text."}]}
        ]
        db.execute(
            """INSERT INTO passages (exam_type, section_no, title, topic, texts, word_count,
            difficulty, status)
            VALUES ('academic', %s, %s, 'science', %s, 750, 3, 'approved') RETURNING id""",
            (section_no, f"Passage {section_no}", json.dumps(texts)),
        )
        passage = db.fetchone()
        assert passage is not None
        db.execute(
            """INSERT INTO sections (test_id, section_no, passage_id, instructions)
            VALUES (%s, %s, %s, %s) RETURNING id""",
            (seeded.id, section_no, passage["id"], f"Passage {section_no}"),
        )
        section = db.fetchone()
        assert section is not None
        db.execute(
            """INSERT INTO question_groups (section_id, position, type, instructions,
            word_limit, options, allow_reuse)
            VALUES (%s, 1, 'sentence_completion', 'Complete the sentence.', %s, NULL, false)
            RETURNING id""",
            (section["id"], json.dumps({"max_words": 2, "allow_number": True})),
        )
        group = db.fetchone()
        assert group is not None
        number = section_no
        db.execute(
            """INSERT INTO questions (test_id, group_id, number, prompt, correct_answer,
            accepted_answers, evidence, difficulty, status, prompt_versions)
            VALUES (%s, %s, %s, %s, %s, %s, %s, 3, 'approved', '{}') RETURNING id""",
            (
                seeded.id,
                group["id"],
                number,
                json.dumps({"label": f"Q{number}"}),
                json.dumps("answer"),
                json.dumps(["answer"]),
                json.dumps(
                    {
                        "paragraph": "A",
                        "start_char": 0,
                        "end_char": 6,
                        "quote": "Sample",
                        "role": "supports",
                    }
                ),
            ),
        )
        q = db.fetchone()
        assert q is not None
        seeded.questions[section_no] = [UUID(str(q["id"]))]
    return seeded


def test_reading_exam_answers_respect_deadline_and_grace(
    client: TestClient, db: Cursor, make_user: MakeUser, clock: Clock
) -> None:
    test = _seed_reading_test(db)
    user = make_user()
    exam = Session(client, test, user, "exam")
    q3 = test.questions[3][0]

    # Can answer section 3 immediately without calling section start.
    assert exam.one(q3, {"text": "early"}).status_code == 200

    # At deadline + 5 s (inside 10 s grace): still editable.
    clock.advance(3605)
    assert exam.one(q3, {"text": "in grace"}).status_code == 200

    # At deadline + 11 s (past 10 s grace): locked with 409 answer_not_editable.
    clock.advance(6)
    locked = exam.one(q3, {"text": "too late"})
    assert locked.status_code == 409
    assert locked.json()["error"]["code"] == "answer_not_editable"
    assert exam.saved()[str(q3)] == {"text": "in grace"}

    # Reading practice has no deadline.
    practice_resp = client.post(
        "/api/v1/attempts",
        json={"test_id": str(test.id), "mode": "practice", "section_nos": [2]},
        headers=as_user(user),
    )
    assert practice_resp.status_code == 200
    practice_id = practice_resp.json()["id"]
    clock.advance(7200)
    ok = client.put(
        f"/api/v1/attempts/{practice_id}/answers/{test.questions[2][0]}",
        json={"response": {"text": "still open"}},
        headers=as_user(user),
    )
    assert ok.status_code == 200
