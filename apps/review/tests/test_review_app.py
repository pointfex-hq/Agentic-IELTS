"""Smoke tests for the Streamlit review tool (L-18).

The real Streamlit runtime is not started. The test loads ``apps/review/app.py`` by path
(``app`` is the API package's name) and renders it with a recording fake ``st`` module and
a mocked API client.
"""

from __future__ import annotations

import importlib.util
import json
import re
from contextlib import nullcontext
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

APP_PATH = Path(__file__).resolve().parents[1] / "app.py"
QUESTION_ID = "c3d4e5f6-a7b8-4c9d-8e0f-1a2b3c4d5e6f"
TEST_ID = "2b6c1f0e-7d4a-4e1b-8c3d-5a6b7c8d9e0f"
GROUP_ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
TRANSCRIPT_TEXT = "The new station is near the park entrance and the market."
QUEUE_ROW: dict[str, Any] = {
    "id": QUESTION_ID,
    "test_id": TEST_ID,
    "test_title": "Harbour city transport",
    "section_no": 1,
    "group_id": GROUP_ID,
    "number": 1,
    "type": "form_completion",
    "status": "validated",
    "prompt": {"label": "Surname"},
}
DETAIL: dict[str, Any] = {
    "id": QUESTION_ID,
    "test_id": TEST_ID,
    "test_title": "Harbour city transport",
    "test_status": "draft",
    "section_no": 1,
    "group_id": GROUP_ID,
    "number": 1,
    "type": "form_completion",
    "prompt": {"label": "Surname"},
    "correct_answer": "park",
    "accepted_answers": ["park", "the park"],
    "evidence": {"start_s": 10.0, "end_s": 12.0, "quote": "near the park entrance"},
    "distractor_note": "A nearby street name.",
    "difficulty": 3,
    "status": "validated",
    "validation": {"passed": True, "reasons": [], "solver_answer": "park"},
    "reject_reason": None,
    "group": {
        "type": "form_completion",
        "instructions": "Write NO MORE THAN TWO WORDS for each answer.",
        "word_limit": {"max_words": 2, "allow_number": True},
        "options": None,
        "n_correct": None,
        "allow_reuse": False,
        "image_key": None,
        "template": None,
    },
    "transcript": [{"start_s": 0.0, "end_s": 30.0, "speaker": "1", "text": TRANSCRIPT_TEXT}],
    "audio_url": "/api/v1/audio/files/audio/example.mp3?expires=1&sig=abc",
    "audio_start_s": 7.0,
}


def load_review_app() -> ModuleType:
    spec = importlib.util.spec_from_file_location("review_app_under_test", APP_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeSidebar:
    def __init__(self, owner: FakeStreamlit) -> None:
        self.owner = owner

    def header(self, text: str) -> None:
        self.owner.calls.append(("sidebar.header", text))

    def caption(self, text: str) -> None:
        self.owner.calls.append(("sidebar.caption", text))

    def selectbox(self, label: str, options: list[str], **kwargs: Any) -> str:
        self.owner.calls.append(("sidebar.selectbox", label))
        return options[0]

    def text_input(self, label: str, value: str = "", **kwargs: Any) -> str:
        self.owner.calls.append(("sidebar.text_input", label))
        return value


class FakeComponents:
    def __init__(self, owner: FakeStreamlit) -> None:
        self.owner = owner
        self.v1 = self

    def html(self, body: str, height: int | None = None) -> None:
        self.owner.html_calls.append((body, height))


class FakeRerunError(Exception):
    """Stands in for the exception ``st.rerun`` raises to stop the script."""


class FakeStreamlit:
    """Records the Streamlit calls the review pages make."""

    def __init__(self, clicked: str | None = None) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.html_calls: list[tuple[str, int | None]] = []
        self.json_calls: list[Any] = []
        self.selectbox_keys: dict[str, str | None] = {}
        self.session_state: dict[str, Any] = {}
        self.clicked = clicked
        self.sidebar = FakeSidebar(self)
        self.components = FakeComponents(self)

    def set_page_config(self, **kwargs: Any) -> None:
        self.calls.append(("set_page_config", kwargs))

    def title(self, text: str) -> None:
        self.calls.append(("title", text))

    def subheader(self, text: str) -> None:
        self.calls.append(("subheader", text))

    def caption(self, text: str) -> None:
        self.calls.append(("caption", text))

    def markdown(self, text: str) -> None:
        self.calls.append(("markdown", text))

    def warning(self, text: str) -> None:
        self.calls.append(("warning", text))

    def info(self, text: str) -> None:
        self.calls.append(("info", text))

    def success(self, text: str) -> None:
        self.calls.append(("success", text))

    def error(self, text: str) -> None:
        self.calls.append(("error", text))

    def toast(self, text: str) -> None:
        self.calls.append(("toast", text))

    def text(self, body: str) -> None:
        self.calls.append(("text", body))

    def rerun(self) -> None:
        self.calls.append(("rerun", None))
        raise FakeRerunError

    def json(self, value: Any) -> None:
        self.json_calls.append(value)

    def selectbox(
        self,
        label: str,
        options: list[str],
        format_func: Any = None,
        key: str | None = None,
    ) -> str:
        self.calls.append(("selectbox", label))
        self.selectbox_keys[label] = key
        selected = options[0]
        if format_func is not None:
            self.calls.append(("format_func", format_func(selected)))
        return selected

    def text_input(self, label: str, value: str = "", **kwargs: Any) -> str:
        self.calls.append(("text_input", label))
        return value

    def text_area(self, label: str, value: str = "", **kwargs: Any) -> str:
        self.calls.append(("text_area", label))
        return value

    def form(self, name: str) -> Any:
        self.calls.append(("form", name))
        return nullcontext()

    def form_submit_button(self, label: str) -> bool:
        self.calls.append(("form_submit_button", label))
        return False

    def button(self, label: str, key: str | None = None) -> bool:
        self.calls.append(("button", label))
        return label == self.clicked


class FakeClient:
    base_url = "http://api.test"

    def __init__(self) -> None:
        self.list_calls: list[tuple[str | None, str | None]] = []
        self.get_calls: list[str] = []

    def list_questions(
        self, status: str | None = None, test_id: str | None = None
    ) -> list[dict[str, Any]]:
        self.list_calls.append((status, test_id))
        return [QUEUE_ROW]

    def get_question(self, question_id: str) -> dict[str, Any]:
        self.get_calls.append(question_id)
        return DETAIL

    def patch_question(self, question_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        raise AssertionError("the smoke test does not submit the edit form")

    def approve(self, question_id: str) -> dict[str, Any]:
        raise AssertionError("the smoke test does not click approve")

    def reject(self, question_id: str, reason: str) -> dict[str, Any]:
        raise AssertionError("the smoke test does not click reject")

    def publish(self, test_id: str) -> dict[str, Any]:
        raise AssertionError("the smoke test does not click publish")


def test_review_app_renders_queue_and_detail() -> None:
    app = load_review_app()
    st_ui = FakeStreamlit()
    client = FakeClient()

    app.render_queue(st_ui, client)

    assert client.list_calls == [(None, None)]
    assert client.get_calls == [QUESTION_ID]
    assert ("subheader", "Harbour city transport | Section 1 | Q1") in st_ui.calls
    assert any("validator report" in str(value).lower() for _, value in st_ui.calls)
    assert st_ui.json_calls == [DETAIL["validation"]]
    assert any(
        "**Harbour city transport** - 0/1 approved" in str(value) for _, value in st_ui.calls
    )


def test_review_app_highlights_quote_and_seeks_before_evidence() -> None:
    app = load_review_app()
    st_ui = FakeStreamlit()

    app.render_detail(st_ui, FakeClient(), DETAIL)

    audio_html = next(body for body, _height in st_ui.html_calls if "<audio" in body)
    assert "this.currentTime=7.00" in audio_html
    assert "http://api.test/api/v1/audio/files/audio/example.mp3" in audio_html

    transcript_html = next(body for body, _height in st_ui.html_calls if "park entrance" in body)
    assert "<mark>near the park entrance</mark>" in transcript_html
    assert "&lt;" not in transcript_html  # plain text stays plain


def test_highlight_quote_is_case_insensitive_and_escaped() -> None:
    app = load_review_app()

    rendered = app.highlight_quote("A <b>Park</b> entrance", "park")

    assert "<mark>Park</mark>" in rendered
    assert "&lt;b&gt;" in rendered


def test_absolute_audio_url_keeps_absolute_and_joins_relative() -> None:
    app = load_review_app()

    assert app.absolute_audio_url("http://api.test", "https://cdn.test/a.mp3") == (
        "https://cdn.test/a.mp3"
    )
    assert app.absolute_audio_url("http://api.test/", "/api/v1/audio/a.mp3") == (
        "http://api.test/api/v1/audio/a.mp3"
    )
    assert app.absolute_audio_url("http://api.test", None) is None


def test_reject_reasons_match_the_admin_api_and_the_review_docs() -> None:
    repo = APP_PATH.parents[2]
    schemas = json.loads((repo / "docs/api/openapi.json").read_text(encoding="utf-8"))
    api_reasons = schemas["components"]["schemas"]["AdminRejectReason"]["enum"]
    doc = (repo / "docs/review/reject_reasons.md").read_text(encoding="utf-8")
    doc_reasons = re.findall(r"^\| `([a-z_]+)` \|", doc, flags=re.MULTILINE)

    assert list(load_review_app().REJECT_REASONS) == api_reasons == doc_reasons


class DecisionClient(FakeClient):
    """Records decisions; ``refusal`` is raised from approve, like a refused API call."""

    def __init__(self, refusal: Exception | None = None) -> None:
        super().__init__()
        self.refusal = refusal
        self.decisions: list[tuple[str, str]] = []

    def approve(self, question_id: str) -> dict[str, Any]:
        self.decisions.append(("approve", question_id))
        if self.refusal is not None:
            raise self.refusal
        return DETAIL

    def reject(self, question_id: str, reason: str) -> dict[str, Any]:
        self.decisions.append(("reject", reason))
        return DETAIL

    def publish(self, test_id: str) -> dict[str, Any]:
        self.decisions.append(("publish", test_id))
        return {"id": test_id, "status": "published", "questions": 40, "approved": 40}


def test_question_picker_keeps_its_selection_when_the_queue_changes() -> None:
    app = load_review_app()
    st_ui = FakeStreamlit()

    app.render_queue(st_ui, FakeClient())

    # A keyed picker keeps the chosen question when a decision relabels a queue row;
    # an unkeyed one jumps back to the first question.
    assert st_ui.selectbox_keys["Question"] == app.QUESTION_KEY


@pytest.mark.parametrize(
    ("button", "decision", "notice"),
    [
        ("Approve", ("approve", QUESTION_ID), "Q1 approved."),
        ("Reject", ("reject", "solver_mismatch"), "Q1 rejected: solver_mismatch."),
        ("Publish test", ("publish", TEST_ID), "Harbour city transport published."),
    ],
)
def test_a_decision_reloads_the_page_and_then_shows_a_notice(
    button: str, decision: tuple[str, str], notice: str
) -> None:
    app = load_review_app()
    st_ui = FakeStreamlit(clicked=button)
    client = DecisionClient()

    with pytest.raises(FakeRerunError):
        app.render_detail(st_ui, client, DETAIL)

    assert client.decisions == [decision]
    assert st_ui.session_state == {app.NOTICE_KEY: notice}

    after = FakeStreamlit()
    after.session_state = st_ui.session_state
    app.render_queue(after, FakeClient())

    assert ("toast", notice) in after.calls
    assert after.session_state == {}


def test_a_refused_decision_shows_the_error_without_reloading() -> None:
    app = load_review_app()
    st_ui = FakeStreamlit(clicked="Approve")

    refusal = app.ReviewApiError("API error: Invalid request parameters.")
    app.render_detail(st_ui, DecisionClient(refusal), DETAIL)

    assert ("error", "API error: Invalid request parameters.") in st_ui.calls
    assert ("rerun", None) not in st_ui.calls
    assert st_ui.session_state == {}


def test_detail_shows_the_group_instructions_and_stored_word_limit() -> None:
    app = load_review_app()
    st_ui = FakeStreamlit()
    detail = {
        **DETAIL,
        "group": {**DETAIL["group"], "template": "Station: {{1}}", "image_key": "plans/a.png"},
    }

    app.render_detail(st_ui, FakeClient(), detail)

    assert ("markdown", "**Instructions:** Write NO MORE THAN TWO WORDS for each answer.") in (
        st_ui.calls
    )
    assert ("caption", "Stored word limit: 2 word(s) and/or a number") in st_ui.calls
    assert ("text", "Station: {{1}}") in st_ui.calls
    assert any("plans/a.png" in str(value) for name, value in st_ui.calls if name == "caption")
    assert ("markdown", "**Distractor note:** A nearby street name.") in st_ui.calls
