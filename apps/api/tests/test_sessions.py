from collections.abc import Callable
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from tests.conftest import SeededTest, as_user, assert_no_private_data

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
