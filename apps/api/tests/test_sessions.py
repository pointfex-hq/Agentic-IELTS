import json
from collections.abc import Callable
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.deps import Cursor

from .conftest import SeededTest, as_user, assert_no_private_data

MakeTest = Callable[..., SeededTest]
MakeUser = Callable[[], UUID]


def test_routes_require_a_signed_in_user(client: TestClient) -> None:
    response = client.get("/api/v1/tests")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_authenticated"


def test_catalog_hides_drafts(client: TestClient, make_test: MakeTest, make_user: MakeUser) -> None:
    published = make_test()
    draft = make_test(status="draft")
    user = make_user()
    rows = client.get("/api/v1/tests", headers=as_user(user)).json()
    ids = {row["id"] for row in rows}
    assert str(published.id) in ids and str(draft.id) not in ids
    item = next(row for row in rows if row["id"] == str(published.id))
    assert item["section_count"] == 4
    assert item["question_types"] == ["form_completion", "mcq_single"]
    detail = client.get(f"/api/v1/tests/{published.id}", headers=as_user(user))
    assert [s["section_no"] for s in detail.json()["sections"]] == [1, 2, 3, 4]
    missing = client.get(f"/api/v1/tests/{draft.id}", headers=as_user(user))
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "test_not_found"


def test_duplicate_start_returns_the_same_attempt(
    client: TestClient, make_test: MakeTest, make_user: MakeUser
) -> None:
    test, user = make_test(), make_user()
    body = {"test_id": str(test.id), "mode": "exam"}
    first = client.post("/api/v1/attempts", json=body, headers=as_user(user))
    second = client.post("/api/v1/attempts", json=body, headers=as_user(user))
    assert first.status_code == second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    practice = client.post(
        "/api/v1/attempts", json={**body, "mode": "practice"}, headers=as_user(user)
    )
    assert practice.json()["id"] != first.json()["id"]


def test_section_rules(client: TestClient, make_test: MakeTest, make_user: MakeUser) -> None:
    test, user = make_test(), make_user()
    exam_partial = client.post(
        "/api/v1/attempts",
        json={"test_id": str(test.id), "mode": "exam", "section_nos": [1, 2]},
        headers=as_user(user),
    )
    assert exam_partial.status_code == 422
    assert exam_partial.json()["error"]["code"] == "invalid_sections"
    practice = client.post(
        "/api/v1/attempts",
        json={"test_id": str(test.id), "mode": "practice", "section_nos": [3]},
        headers=as_user(user),
    ).json()
    assert [s["section_no"] for s in practice["sections"]] == [3]
    outside = client.post(
        f"/api/v1/attempts/{practice['id']}/sections/1/start", headers=as_user(user)
    )
    assert outside.status_code == 409


def test_only_the_owner_can_read_or_start(
    client: TestClient, make_test: MakeTest, make_user: MakeUser
) -> None:
    test, owner, other = make_test(), make_user(), make_user()
    attempt = client.post(
        "/api/v1/attempts", json={"test_id": str(test.id), "mode": "exam"}, headers=as_user(owner)
    ).json()
    for response in (
        client.get(f"/api/v1/attempts/{attempt['id']}", headers=as_user(other)),
        client.post(f"/api/v1/attempts/{attempt['id']}/sections/1/start", headers=as_user(other)),
    ):
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "forbidden"
    unknown = client.get(f"/api/v1/attempts/{uuid4()}", headers=as_user(owner))
    assert unknown.status_code == 404


def test_section_start_is_idempotent_and_advances_current_section(
    client: TestClient, make_test: MakeTest, make_user: MakeUser
) -> None:
    test, user = make_test(), make_user()
    attempt = client.post(
        "/api/v1/attempts", json={"test_id": str(test.id), "mode": "exam"}, headers=as_user(user)
    ).json()
    assert attempt["current_section"] is None
    url = f"/api/v1/attempts/{attempt['id']}/sections/1/start"
    first = client.post(url, headers=as_user(user)).json()
    again = client.post(url, headers=as_user(user)).json()
    assert first["started_at"] is not None and first["started_at"] == again["started_at"]
    state = client.get(f"/api/v1/attempts/{attempt['id']}", headers=as_user(user)).json()
    assert state["current_section"] == 1


def test_attempt_state_never_contains_private_fields(
    client: TestClient, make_test: MakeTest, make_user: MakeUser
) -> None:
    test, user, other = make_test(), make_user(), make_user()
    headers = as_user(user)
    attempt = client.post(
        "/api/v1/attempts", json={"test_id": str(test.id), "mode": "exam"}, headers=headers
    )
    attempt_id = attempt.json()["id"]
    responses = [
        client.get("/api/v1/tests", headers=headers),
        client.get(f"/api/v1/tests/{test.id}", headers=headers),
        attempt,
        client.post(f"/api/v1/attempts/{attempt_id}/sections/1/start", headers=headers),
        client.get(f"/api/v1/attempts/{attempt_id}", headers=headers),
        client.get(f"/api/v1/attempts/{attempt_id}", headers=as_user(other)),
        client.post(f"/api/v1/attempts/{attempt_id}/sections/9/start", headers=headers),
    ]
    state = responses[4].json()
    served = {q["id"] for s in state["sections"] for g in s["groups"] for q in g["questions"]}
    assert served == {str(q) for ids in test.questions.values() for q in ids}
    for response in responses:
        assert_no_private_data(response.json(), test.private_values)


def _seed_reading_test(
    db: Cursor, *, exam_type: str = "academic", status: str = "published"
) -> tuple[SeededTest, list[str], list[str]]:
    """Seed a 3-section Reading test with passages; returns (seeded, titles, passage_snippets)."""
    # TODO(R-02): build via ReadingTestContent fixture once R-02/R-04 merge.
    db.execute(
        """INSERT INTO tests (title, status, module, exam_type, blueprint)
        VALUES (%s, %s, 'reading', %s, '{}') RETURNING id""",
        (f"Reading {exam_type} {uuid4().hex[:6]}", status, exam_type),
    )
    test_row = db.fetchone()
    assert test_row is not None
    seeded = SeededTest(UUID(str(test_row["id"])))
    titles: list[str] = []
    snippets: list[str] = []
    number = 0
    for section_no in (1, 2, 3):
        title = f"Passage {section_no}: History of Signal Towers"
        snippet = f"UniqueBodyText{uuid4().hex[:8]} in paragraph A."
        titles.append(title)
        snippets.append(snippet)
        texts = [
            {
                "heading": None if exam_type == "academic" else f"Text {section_no}",
                "paragraphs": [{"label": "A", "text": f"The archive notes {snippet}"}],
            }
        ]
        db.execute(
            """INSERT INTO passages (exam_type, section_no, title, topic, texts, word_count,
            difficulty, status)
            VALUES (%s, %s, %s, 'history', %s, 750, 3, 'approved') RETURNING id""",
            (exam_type, section_no, title, json.dumps(texts)),
        )
        passage = db.fetchone()
        assert passage is not None
        db.execute(
            """INSERT INTO sections (test_id, section_no, passage_id, instructions)
            VALUES (%s, %s, %s, %s) RETURNING id""",
            (seeded.id, section_no, passage["id"], f"Reading Passage {section_no}"),
        )
        section = db.fetchone()
        assert section is not None
        groups = [
            ("sentence_completion", {"max_words": 2, "allow_number": True}, None, 2),
            ("mcq_single", None, [{"key": k, "text": f"Option {k}"} for k in "ABC"], 1),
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
                secret = f"Readingsecret{uuid4().hex[:8]}"
                answer = "B" if options else secret
                quote = f"Reading quote {uuid4().hex[:8]}"
                note = f"Reading note {uuid4().hex[:8]}"
                evidence = {
                    "paragraph": "A",
                    "start_char": 0,
                    "end_char": 12,
                    "quote": quote,
                    "role": "supports",
                }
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
                        json.dumps(evidence),
                        note,
                    ),
                )
                q = db.fetchone()
                assert q is not None
                qid = UUID(str(q["id"]))
                ids.append(qid)
                if options:
                    seeded.choice_questions.add(qid)
                else:
                    seeded.private_values.add(secret)
                seeded.private_values.update({quote, note})
        seeded.questions[section_no] = ids
    return seeded, titles, snippets


def test_catalog_filters_by_module_and_exam_type(
    client: TestClient, db: Cursor, make_test: MakeTest, make_user: MakeUser
) -> None:
    listening = make_test()
    academic, _, _ = _seed_reading_test(db, exam_type="academic", status="published")
    general, _, _ = _seed_reading_test(db, exam_type="general", status="published")
    draft_reading, _, _ = _seed_reading_test(db, exam_type="academic", status="draft")
    headers = as_user(make_user())

    default_rows = client.get("/api/v1/tests", headers=headers).json()
    default_ids = {r["id"] for r in default_rows}
    assert str(listening.id) in default_ids
    assert str(academic.id) not in default_ids
    assert str(general.id) not in default_ids
    listening_item = next(r for r in default_rows if r["id"] == str(listening.id))
    assert listening_item["module"] == "listening"
    assert listening_item["exam_type"] is None

    explicit_listening = client.get("/api/v1/tests?module=listening", headers=headers).json()
    assert {r["id"] for r in explicit_listening} == default_ids

    all_reading = client.get("/api/v1/tests?module=reading", headers=headers).json()
    all_reading_ids = {r["id"] for r in all_reading}
    assert str(academic.id) in all_reading_ids
    assert str(general.id) in all_reading_ids
    assert str(listening.id) not in all_reading_ids
    assert str(draft_reading.id) not in all_reading_ids

    acad_rows = client.get(
        "/api/v1/tests?module=reading&exam_type=academic", headers=headers
    ).json()
    acad_ids = {r["id"] for r in acad_rows}
    assert str(academic.id) in acad_ids
    assert str(general.id) not in acad_ids
    acad_item = next(r for r in acad_rows if r["id"] == str(academic.id))
    assert acad_item["module"] == "reading"
    assert acad_item["exam_type"] == "academic"
    assert acad_item["section_count"] == 3

    gen_rows = client.get("/api/v1/tests?module=reading&exam_type=general", headers=headers).json()
    gen_ids = {r["id"] for r in gen_rows}
    assert str(general.id) in gen_ids
    assert str(academic.id) not in gen_ids

    bad_module = client.get("/api/v1/tests?module=writing", headers=headers)
    assert bad_module.status_code == 422
    assert bad_module.json()["error"]["code"] == "invalid_request"

    bad_exam_type = client.get("/api/v1/tests?module=reading&exam_type=invalid", headers=headers)
    assert bad_exam_type.status_code == 422
    assert bad_exam_type.json()["error"]["code"] == "invalid_request"


def test_reading_test_detail_includes_passage_titles_without_text_or_private_data(
    client: TestClient, db: Cursor, make_user: MakeUser
) -> None:
    reading, titles, snippets = _seed_reading_test(db, exam_type="academic", status="published")
    headers = as_user(make_user())

    response = client.get(f"/api/v1/tests/{reading.id}", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["module"] == "reading"
    assert body["exam_type"] == "academic"
    assert len(body["sections"]) == 3
    for idx, section in enumerate(body["sections"], start=1):
        assert section["section_no"] == idx
        assert section["title"] == titles[idx - 1]
        assert section["n_questions"] == 3
        assert section["question_types"] == ["mcq_single", "sentence_completion"]
    # Passage body text and private marking fields must never appear in test detail.
    assert_no_private_data(body, reading.private_values | set(snippets))


def test_reading_exam_attempt_sets_shared_deadline_and_serves_passages(
    client: TestClient, db: Cursor, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AUDIO_URL_SECRET", "test-audio-secret")
    reading, titles, _ = _seed_reading_test(db, exam_type="academic", status="published")
    headers = as_user(make_user())

    bad = client.post(
        "/api/v1/attempts",
        json={"test_id": str(reading.id), "mode": "exam", "section_nos": [1, 2]},
        headers=headers,
    )
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "invalid_sections"

    first = client.post(
        "/api/v1/attempts",
        json={"test_id": str(reading.id), "mode": "exam"},
        headers=headers,
    )
    assert first.status_code == 200
    state = first.json()
    assert state["module"] == "reading"
    assert state["exam_type"] == "academic"
    assert state["deadline_at"] == "2026-01-15T10:00:00Z"
    assert state["server_now"] == "2026-01-15T09:00:00Z"
    assert [s["section_no"] for s in state["sections"]] == [1, 2, 3]
    for idx, section in enumerate(state["sections"], start=1):
        assert section["started_at"] == "2026-01-15T09:00:00Z"
        assert section["deadline_at"] == "2026-01-15T10:00:00Z"
        passage = section["passage"]
        assert passage is not None
        assert passage["section_no"] == idx
        assert passage["title"] == titles[idx - 1]
        assert "topic" not in passage and "difficulty" not in passage
    assert_no_private_data(state, reading.private_values)

    # Idempotent start returns the same attempt.
    second = client.post(
        "/api/v1/attempts",
        json={"test_id": str(reading.id), "mode": "exam"},
        headers=headers,
    )
    assert second.status_code == 200
    assert second.json()["id"] == state["id"]

    # Section start is an idempotent no-op and preserves the deadline.
    sec2 = client.post(f"/api/v1/attempts/{state['id']}/sections/2/start", headers=headers)
    assert sec2.status_code == 200
    assert sec2.json()["deadline_at"] == "2026-01-15T10:00:00Z"

    # Audio and transcript endpoints return 404 on Reading attempts.
    audio = client.get(f"/api/v1/attempts/{state['id']}/sections/1/audio", headers=headers)
    assert audio.status_code == 404
    assert audio.json()["error"]["code"] == "not_found"
    transcript = client.get(
        f"/api/v1/attempts/{state['id']}/sections/1/transcript", headers=headers
    )
    assert transcript.status_code == 404
    assert transcript.json()["error"]["code"] == "not_found"


def test_reading_practice_single_section_has_no_deadline(
    client: TestClient, db: Cursor, make_user: MakeUser
) -> None:
    reading, titles, _ = _seed_reading_test(db, exam_type="general", status="published")
    headers = as_user(make_user())

    response = client.post(
        "/api/v1/attempts",
        json={"test_id": str(reading.id), "mode": "practice", "section_nos": [2]},
        headers=headers,
    )
    assert response.status_code == 200
    state = response.json()
    assert state["module"] == "reading"
    assert state["exam_type"] == "general"
    assert state["deadline_at"] is None
    assert [s["section_no"] for s in state["sections"]] == [2]
    assert state["sections"][0]["deadline_at"] is None
    assert state["sections"][0]["passage"]["title"] == titles[1]
