from fastapi import FastAPI

from app.main import app


def test_api_app_is_fastapi_instance() -> None:
    assert isinstance(app, FastAPI)


def test_tests_catalog_declares_module_and_exam_type_query_params() -> None:
    op = app.openapi()["paths"]["/api/v1/tests"]["get"]
    params = {p["name"]: p for p in op.get("parameters", []) if p["in"] == "query"}
    assert "module" in params
    assert params["module"]["schema"].get("default") == "listening"
    assert "exam_type" in params
