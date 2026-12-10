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
        ],
        "post": [
            "auth/register",
            "auth/login",
            "attempts",
            "attempts/{id}/sections/{n}/start",
            "attempts/{id}/submit",
            "admin/questions/{id}/approve",
            "admin/questions/{id}/reject",
            "admin/audio",
        ],
        "put": ["attempts/{id}/answers", "attempts/{id}/answers/{question_id}"],
        "patch": ["admin/questions"],
    }
    for method, routes in expected.items():
        for route in routes:
            assert method in paths["/api/v1/" + route]
    assert "get" in paths["/health"] and "get" in paths["/ready"]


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
