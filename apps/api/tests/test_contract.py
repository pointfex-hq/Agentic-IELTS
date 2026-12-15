import json
from pathlib import Path
from typing import Any

from app.main import app


def test_schema_is_current() -> None:
    assert (
        Path("docs/api/openapi.json").read_text()
        == json.dumps(app.openapi(), sort_keys=True, indent=2) + "\n"
    )


def test_required_operations() -> None:
    paths = app.openapi()["paths"]
    expected = {
        "get": [
            "auth/me",
            "tests",
            "tests/{id}",
            "attempts/{id}",
            "attempts/{id}/sections/{n}/audio",
            "attempts/{id}/result",
            "attempts/{id}/feedback",
            "me/progress",
            "me/recommendations",
            "admin/questions",
            "admin/questions/{id}",
        ],
        "post": [
            "auth/register",
            "auth/login",
            "auth/refresh",
            "attempts",
            "attempts/{id}/sections/{n}/start",
            "attempts/{id}/submit",
            "admin/questions/{id}/approve",
            "admin/questions/{id}/reject",
            "admin/tests/{id}/publish",
            "admin/audio",
        ],
        "put": ["attempts/{id}/answers", "attempts/{id}/answers/{question_id}"],
        "patch": ["admin/questions/{id}"],
    }
    for method, routes in expected.items():
        for route in routes:
            assert method in paths["/api/v1/" + route]
    assert "get" in paths["/health"] and "get" in paths["/ready"]


def test_refresh_reads_the_refresh_cookie() -> None:
    operation = app.openapi()["paths"]["/api/v1/auth/refresh"]["post"]
    parameters = {(item["in"], item["name"]) for item in operation.get("parameters", [])}
    assert parameters == {("cookie", "refresh_token")}


def test_public_responses_exclude_private_fields() -> None:
    spec = app.openapi()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            assert not {
                "correct_answer",
                "accepted_answers",
                "evidence",
                "distractor_note",
            }.intersection(node.get("properties", {}))
            if "$ref" in node:
                walk(spec["components"]["schemas"][node["$ref"].split("/")[-1]])
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    for path, operations in spec["paths"].items():
        if "/admin/" in path or path.endswith(("/result", "/feedback", "/submit")):
            continue
        for operation in operations.values():
            walk(operation["responses"])


def _resolve(spec: dict[str, Any], node: dict[str, Any]) -> dict[str, Any]:
    while "$ref" in node:
        node = spec["components"]["schemas"][node["$ref"].split("/")[-1]]
    if node.get("type") == "array":
        return _resolve(spec, node["items"])
    return node


def test_every_success_response_has_an_example() -> None:
    spec = app.openapi()
    missing = []
    for path, operations in spec["paths"].items():
        if not path.startswith("/api/v1/") or "/admin/" in path:
            continue  # admin returns the libs/core Question model; internal tool only
        for method, operation in operations.items():
            ok = operation["responses"].get("200", {})
            schema = ok.get("content", {}).get("application/json", {}).get("schema")
            if schema is None or not schema:
                continue
            if "examples" not in _resolve(spec, schema):
                missing.append(f"{method.upper()} {path}")
    assert missing == []


def test_examples_validate_against_their_models() -> None:
    from pydantic import BaseModel

    from app.schemas import http

    models = [
        value
        for value in vars(http).values()
        if isinstance(value, type) and issubclass(value, BaseModel) and value is not BaseModel
    ]
    checked = 0
    for model in models:
        extra = model.model_config.get("json_schema_extra")
        examples = extra.get("examples") if isinstance(extra, dict) else None
        if isinstance(examples, list):
            for example in examples:
                model.model_validate(example)
                checked += 1
    assert checked >= 12


def test_private_fields_absent_from_pre_submit_examples() -> None:
    from app.schemas.http import AttemptState, SavedAnswer

    for model in (AttemptState, SavedAnswer):
        text = json.dumps(model.model_config.get("json_schema_extra"))
        for key in ("correct_answer", "accepted_answers", "evidence", "distractor_note"):
            assert key not in text


def test_errors_use_the_envelope() -> None:
    from uuid import uuid4

    from fastapi.testclient import TestClient

    from app.errors import ApiError, ErrorCode, ItemFailure
    from app.main import create_app

    question = uuid4()
    service = create_app()

    @service.get("/api-error")
    def boom() -> None:
        failure = ItemFailure(question, ErrorCode.INVALID_ANSWER_PAYLOAD)
        raise ApiError(422, ErrorCode.INVALID_ANSWER_PAYLOAD, [failure])

    client = TestClient(service)
    missing = client.get("/api/v1/nope")
    assert missing.status_code == 404
    assert missing.json() == {"error": {"code": "not_found", "message": "Not found."}}
    assert client.delete("/health").json()["error"]["code"] == "invalid_request"
    invalid = client.post("/api/v1/auth/login", json={"email": "x"})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "invalid_request"
    body = client.get("/api-error").json()
    assert body["error"]["code"] == "invalid_answer_payload"
    assert body["error"]["items"] == [
        {"question_id": str(question), "code": "invalid_answer_payload"}
    ]
