"""Tests for the Reading mode of the review tool (R-39).

The helpers are tested as pure functions. The pages run in Streamlit's own test runtime
against a fake admin API placed under ``urlopen``, so the HTTP client is covered too.
Titles, passages and questions are original.
"""

from __future__ import annotations

import importlib.util
import io
import json
from copy import deepcopy
from email.message import Message
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request
from uuid import UUID

import pytest
from streamlit.testing.v1 import AppTest

APP_PATH = Path(__file__).resolve().parents[1] / "app.py"
TEST_ID = str(UUID(int=1))
HOSTILE = '<script>alert("x")</script> & <img src=x onerror=alert(1)>'
PARAGRAPH_A = "The harbour crew painted the old crane before the spring tides."
PARAGRAPH_C = "A second team measured how quickly the new paint faded."
QUOTE = "painted the old crane"


@pytest.fixture(scope="module")
def app() -> ModuleType:
    spec = importlib.util.spec_from_file_location("review_app_reading_test", APP_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def evidence_for(text: str, quote: str, paragraph: str = "A") -> dict[str, Any]:
    start = text.index(quote)
    return {
        "paragraph": paragraph,
        "start_char": start,
        "end_char": start + len(quote),
        "quote": quote,
        "role": "supports",
    }


def make_detail(number: int, **changes: Any) -> dict[str, Any]:
    section_no = 1 if number <= 13 else 2 if number <= 26 else 3
    detail: dict[str, Any] = {
        "id": str(UUID(int=1000 + number)),
        "test_id": TEST_ID,
        "test_title": "Harbour paint trial",
        "test_status": "draft",
        "module": "reading",
        "section_no": section_no,
        "group_id": str(UUID(int=100 + section_no)),
        "number": number,
        "type": "true_false_not_given",
        "prompt": {"statement": f"Statement number {number}."},
        "correct_answer": "TRUE",
        "accepted_answers": [],
        "evidence": evidence_for(PARAGRAPH_A, QUOTE),
        "evidence_paragraph_text": PARAGRAPH_A,
        "distractor_note": "The crane is named once.",
        "difficulty": 3,
        "status": "validated",
        "validation": {"passed": True, "reasons": []},
        "reject_reason": None,
        "group": {
            "type": "true_false_not_given",
            "instructions": "Decide whether each statement agrees with the passage.",
            "word_limit": None,
            "options": [{"key": "TRUE", "text": "True"}, {"key": "FALSE", "text": "False"}],
            "n_correct": None,
            "allow_reuse": True,
            "image_key": None,
            "template": None,
        },
        "transcript": [],
        "audio_url": None,
        "audio_start_s": 0.0,
    }
    return {**detail, **changes}


def failed(*codes: str) -> dict[str, Any]:
    return {"passed": False, "reasons": [{"code": code, "detail": "why"} for code in codes]}


# ------------------------------------------------------------------ highlight builder


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (0, 2, "<mark>ab</mark>cd"),
        (2, 4, "ab<mark>cd</mark>"),
        (0, 4, "<mark>abcd</mark>"),
        (1, 2, "a<mark>b</mark>cd"),
        (-3, 1, "<mark>a</mark>bcd"),
        (3, 99, "abc<mark>d</mark>"),
        (4, 9, "abcd"),
        (50, 60, "abcd"),
        (-9, -2, "abcd"),
        (2, 2, "abcd"),
        (3, 1, "abcd"),
    ],
)
def test_highlight_range_edges(app: ModuleType, start: int, end: int, expected: str) -> None:
    assert app.highlight_range("abcd", start, end) == expected


def test_highlight_range_of_empty_text(app: ModuleType) -> None:
    assert app.highlight_range("", 0, 5) == ""


@pytest.mark.parametrize("start", range(-1, len(HOSTILE) + 2, 3))
def test_highlight_range_escapes_hostile_text_at_every_cut(app: ModuleType, start: int) -> None:
    rendered = app.highlight_range(HOSTILE, start, start + 7)

    without_mark = rendered.replace("<mark>", "").replace("</mark>", "")
    assert "<" not in without_mark and ">" not in without_mark and '"' not in without_mark


def test_highlight_range_counts_characters_not_escaped_entities(app: ModuleType) -> None:
    assert app.highlight_range("a & b < c", 4, 5) == "a &amp; <mark>b</mark> &lt; c"


# ------------------------------------------------------------------ evidence and passage


def test_only_the_evidence_paragraph_is_highlighted(app: ModuleType) -> None:
    paragraphs = [("A", PARAGRAPH_A), ("C", PARAGRAPH_C)]

    rendered = app.passage_html(paragraphs, evidence_for(PARAGRAPH_A, QUOTE))

    assert f"<strong>A</strong> The harbour crew <mark>{QUOTE}</mark> before" in rendered
    assert f"<strong>C</strong> {PARAGRAPH_C}" in rendered
    assert rendered.count("<mark>") == 1
    assert "<mark>" not in app.passage_html(paragraphs)


def test_passage_paragraphs_come_from_one_section_in_label_order(app: ModuleType) -> None:
    details = [
        make_detail(
            1,
            evidence=evidence_for(PARAGRAPH_C, "new paint", "C"),
            evidence_paragraph_text=PARAGRAPH_C,
        ),
        make_detail(2),
        make_detail(3),
        make_detail(4, evidence_paragraph_text=None),
        make_detail(14, evidence_paragraph_text="Another passage."),
    ]

    assert app.passage_paragraphs(details, 1) == [("A", PARAGRAPH_A), ("C", PARAGRAPH_C)]
    assert app.passage_paragraphs(details, 3) == []


@pytest.mark.parametrize(
    ("changes", "text", "expected"),
    [
        ({}, PARAGRAPH_A, None),
        ({}, None, "no paragraph A"),
        ({"quote": "blue crane"}, PARAGRAPH_A, "word for word"),
        ({"end_char": 999}, PARAGRAPH_A, "outside paragraph A"),
        ({"start_char": 0}, PARAGRAPH_A, "not the quote"),
    ],
)
def test_evidence_problem(
    app: ModuleType, changes: dict[str, Any], text: str | None, expected: str | None
) -> None:
    problem = app.evidence_problem({**evidence_for(PARAGRAPH_A, QUOTE), **changes}, text)

    assert problem is None if expected is None else expected in problem


def test_every_content_field_is_escaped(app: ModuleType) -> None:
    detail = make_detail(
        1,
        prompt={"statement": HOSTILE},
        correct_answer=HOSTILE,
        accepted_answers=[HOSTILE],
        evidence={**evidence_for(HOSTILE, HOSTILE), "paragraph": HOSTILE},
        evidence_paragraph_text=HOSTILE,
        distractor_note=HOSTILE,
        reject_reason=HOSTILE,
        validation={"passed": False, "notes": [HOSTILE], "reasons": [{"code": HOSTILE}]},
    )
    detail["group"] = {
        **detail["group"],
        "instructions": HOSTILE,
        "template": HOSTILE,
        "image_key": HOSTILE,
        "options": [{"key": HOSTILE, "text": HOSTILE}],
    }

    rendered = (
        app.reading_question_html(detail)
        + app.group_html(detail, {})
        + app.passage_html([(HOSTILE, HOSTILE)], detail["evidence"])
    )

    assert "<script" not in rendered and "<img" not in rendered
    assert "&lt;script&gt;" in rendered


def test_question_html_shows_what_a_reviewer_needs(app: ModuleType) -> None:
    detail = make_detail(
        5,
        correct_answer="crane",
        accepted_answers=["crane", "the crane"],
        validation={**failed("ambiguous"), "solver_answer": "boat", "notes": ["Dropped 'x'."]},
    )

    rendered = app.reading_question_html(detail)

    for expected in (
        "Q5. Statement number 5.",
        "<strong>Key:</strong> crane",
        "crane | the crane",
        "<strong>Evidence role:</strong> supports",
        f"<mark>{QUOTE}</mark>",
        "The crane is named once.",
        "<strong>Verdict codes:</strong> ambiguous",
        "&quot;solver_answer&quot;: &quot;boat&quot;",
        "Dropped &#x27;x&#x27;.",
    ):
        assert expected in rendered
    assert "Check the evidence" not in rendered


def test_group_template_shows_question_numbers(app: ModuleType) -> None:
    detail = make_detail(7)
    detail["group"] = {
        **detail["group"],
        "template": f"Colour: {{{{Q:{detail['id']}}}}}",
        "word_limit": {"max_words": 2, "allow_number": False},
    }

    rendered = app.group_html(detail, {detail["id"]: 7})

    assert "Colour: [Q7]" in rendered
    assert "2 word(s)" in rendered


# ------------------------------------------------------------------ queue and progress


def test_queue_puts_dangerous_verdicts_first(app: ModuleType) -> None:
    details = [
        make_detail(1),
        make_detail(2, validation=failed("solver_mismatch")),
        make_detail(3, validation=None, reject_reason="ambiguous", status="rejected"),
        make_detail(4, validation=failed("ambiguous")),
        make_detail(5, validation=failed("ambiguous", "tfng_disagreement")),
        make_detail(6, validation={"notes": ["ambiguous wording"]}),
    ]
    rows = [{"id": d["id"], "number": d["number"]} for d in reversed(details)]

    queue = app.sort_reading_queue(rows, {d["id"]: d for d in details})

    assert [row["number"] for row in queue] == [5, 3, 4, 1, 2, 6]


def test_queue_without_details_stays_in_number_order(app: ModuleType) -> None:
    rows = [{"id": "b", "number": 2}, {"id": "a", "number": 1}]

    assert [row["number"] for row in app.sort_reading_queue(rows, {})] == [1, 2]


@pytest.mark.parametrize(
    ("approved", "total", "expected"),
    [(0, 0, (0, False)), (39, 40, (39, False)), (39, 39, (39, False)), (40, 40, (40, True))],
)
def test_reading_progress(
    app: ModuleType, approved: int, total: int, expected: tuple[int, bool]
) -> None:
    rows = [{"status": "approved" if i < approved else "validated"} for i in range(total)]

    assert app.reading_progress(rows) == expected


# ------------------------------------------------------------------ edits


def edit(app: ModuleType, detail: dict[str, Any], **changes: str) -> dict[str, Any]:
    fields = {
        "answer": app.format_answer(detail["correct_answer"]),
        "accepted": "\n".join(detail["accepted_answers"]),
        "paragraph": detail["evidence"]["paragraph"],
        "quote": detail["evidence"]["quote"],
        "role": detail["evidence"]["role"],
    }
    patch: dict[str, Any] = app.reading_patch(detail, {"A": PARAGRAPH_A}, **{**fields, **changes})
    return patch


def test_patch_sends_only_the_changed_fields(app: ModuleType) -> None:
    text = make_detail(1, correct_answer="crane", accepted_answers=["crane"])

    assert edit(app, make_detail(1), answer="FALSE") == {"correct_answer": "FALSE"}
    assert edit(app, make_detail(1, correct_answer=["A", "B"]), answer="A / C") == {
        "correct_answer": ["A", "C"]
    }
    assert edit(app, text, accepted="crane\n\n old crane ") == {
        "accepted_answers": ["crane", "old crane"]
    }
    assert edit(app, text, quote="old crane\n") == {
        "evidence": {"paragraph": "A", "quote": "old crane", "role": "supports"}
    }
    assert edit(app, text, role="contradicts") == {
        "evidence": {"paragraph": "A", "quote": QUOTE, "role": "contradicts"}
    }


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({}, "Nothing was changed"),
        ({"answer": " "}, "cannot be empty"),
        ({"answer": "boat"}, "must include the correct answer"),
        ({"accepted": ""}, "must include the correct answer"),
        ({"quote": "blue crane"}, "exactly"),
        ({"quote": "  "}, "needs a paragraph label and a quote"),
    ],
)
def test_patch_explains_a_refused_edit(
    app: ModuleType, changes: dict[str, str], message: str
) -> None:
    detail = make_detail(1, correct_answer="crane", accepted_answers=["crane"])

    with pytest.raises(ValueError, match=message):
        edit(app, detail, **changes)


# ------------------------------------------------------------------ pages


class FakeAdminApi:
    """The admin endpoints the tool calls, on top of a dict of question details."""

    def __init__(self, details: list[dict[str, Any]]) -> None:
        self.details = {detail["id"]: deepcopy(detail) for detail in details}
        self.calls: list[tuple[str, str, Any]] = []

    def __call__(self, request: Request, timeout: float) -> io.BytesIO:
        url = urlsplit(request.full_url)
        path = url.path.removeprefix("/api/v1/admin/")
        body = json.loads(request.data) if isinstance(request.data, bytes) else None
        self.calls.append((request.get_method(), f"{path}?{url.query}".rstrip("?"), body))
        return io.BytesIO(json.dumps(self.answer(path, parse_qs(url.query), body)).encode())

    def answer(self, path: str, query: dict[str, list[str]], body: Any) -> Any:
        if path == "questions":
            module = query.get("module", ["listening"])[0]
            return [d for d in self.details.values() if d["module"] == module]
        kind, item_id, *action = path.split("/")
        if kind == "tests":
            for detail in self.details.values():
                detail["test_status"] = "published"
            return {"id": item_id, "status": "published", "questions": 40, "approved": 40}
        detail = self.details[item_id]
        if action == ["approve"]:
            if (detail["validation"] or {}).get("passed") is False:
                error = {"error": {"code": "invalid_request", "message": "Refused by the API."}}
                raise HTTPError(path, 422, "", Message(), io.BytesIO(json.dumps(error).encode()))
            detail.update(status="approved", reject_reason=None)
        elif action == ["reject"]:
            detail.update(status="rejected", reject_reason=body["reason"])
        elif body is not None:
            if "evidence" in body:  # the API sets the offsets, never the client
                quote = body["evidence"]["quote"]
                offsets = evidence_for(detail["evidence_paragraph_text"], quote)
                body = {**body, "evidence": {**offsets, **body["evidence"]}}
            detail.update(body, status="validated", validation=None)
        return detail

    def writes(self) -> list[tuple[str, str, Any]]:
        return [call for call in self.calls if call[0] != "GET"]


def open_reading(monkeypatch: pytest.MonkeyPatch, api: FakeAdminApi) -> AppTest:
    monkeypatch.setenv("ADMIN_API_KEY", "test-key")
    monkeypatch.setenv("REVIEW_API_URL", "http://api.test")
    monkeypatch.setattr("urllib.request.urlopen", api)
    page = AppTest.from_file(str(APP_PATH), default_timeout=30).run()
    page.sidebar.radio[0].set_value("Reading").run()
    assert not page.exception
    return page


def page_html(page: AppTest) -> str:
    return "\n".join(element.proto.body for element in page.get("html"))


def click(page: AppTest, label: str) -> None:
    next(button for button in page.button if button.label == label).click().run()
    assert not page.exception


def picker(page: AppTest, label: str) -> Any:
    return next(box for box in page.selectbox if box.label == label)


def test_listening_is_the_default_and_does_not_send_a_module(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api = FakeAdminApi([make_detail(1)])
    monkeypatch.setenv("ADMIN_API_KEY", "test-key")
    monkeypatch.setattr("urllib.request.urlopen", api)

    page = AppTest.from_file(str(APP_PATH), default_timeout=30).run()

    assert not page.exception
    assert page.title[0].value == "Listening question review"
    assert api.calls == [("GET", "questions", None)]


def test_reviewer_sees_the_test_and_dangerous_questions_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    details = [make_detail(number) for number in range(1, 41)]
    details[29] = make_detail(30, validation=failed("tfng_disagreement"))

    page = open_reading(monkeypatch, FakeAdminApi(details))

    assert page.title[0].value == "Reading question review"
    assert any("Full passage unavailable" in item.value for item in page.warning)
    assert picker(page, "Question").options[:2] == [
        "Q30 | Passage 3 | validated | tfng_disagreement",
        "Q1 | Passage 1 | validated",
    ]
    assert [heading.value for heading in page.subheader] == [f"Passage {n}" for n in (1, 2, 3)]
    assert any("0 / 40 approved" in text.value for text in page.markdown)
    assert any("NOT GIVEN" in text.value for text in page.markdown)
    body = page_html(page)
    assert f"<strong>A</strong> The harbour crew <mark>{QUOTE}</mark>" in body
    assert all(f"Statement number {number}." in body for number in range(1, 41))
    publish = next(button for button in page.button if button.label == "Publish test")
    assert publish.disabled


def test_both_views_include_uncited_paragraphs_in_text_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    passage = {
        "id": str(UUID(int=88)),
        "section_no": 1,
        "title": "Paint & tide",
        "texts": [
            {
                "heading": "Trial <one>",
                "paragraphs": [
                    {"label": "A", "text": PARAGRAPH_A},
                    {"label": "B", "text": f"Uncited <notice> {QUOTE}"},
                ],
            },
            {"heading": "Results", "paragraphs": [{"label": "C", "text": PARAGRAPH_C}]},
        ],
        "glossary": {"quay": "A <landing> place"},
    }
    second = make_detail(
        2,
        passage=passage,
        evidence=evidence_for(PARAGRAPH_C, "new paint", "C"),
        evidence_paragraph_text=PARAGRAPH_C,
    )
    api = FakeAdminApi([make_detail(1, passage=passage), second])
    page = open_reading(monkeypatch, api)
    assert [tab.label for tab in page.tabs] == ["Review queue", "Whole test"]
    for tab in page.tabs:
        body = "\n".join(element.proto.body for element in tab.get("html"))
        markers = [
            "Paint &amp; tide",
            "Trial &lt;one&gt;",
            "<strong>A</strong>",
            "<strong>B</strong> Uncited &lt;notice&gt;",
            "Results",
            "<strong>C</strong>",
        ]
        positions = [body.index(marker) for marker in markers]
        assert positions == sorted(positions)
        assert body.count("Uncited") == 1
        assert "A &lt;landing&gt; place" in body
        assert f"Uncited &lt;notice&gt; {QUOTE}" in body
        assert f"The harbour crew <mark>{QUOTE}</mark>" in body
    assert all("Full passage unavailable" not in item.value for item in page.warning)
    picker(page, "Question").set_value(second["id"]).run()
    queue = "\n".join(element.proto.body for element in page.tabs[0].get("html"))
    assert "the <mark>new paint</mark> faded" in queue
    assert f"<mark>{QUOTE}</mark>" not in queue


def test_reviewer_approves_and_then_publishes(monkeypatch: pytest.MonkeyPatch) -> None:
    details = [make_detail(number, status="approved") for number in range(1, 41)]
    details[7] = make_detail(8)
    api = FakeAdminApi(details)
    page = open_reading(monkeypatch, api)
    picker(page, "Question").set_value(details[7]["id"]).run()

    click(page, "Approve")

    assert api.writes() == [("POST", f"questions/{details[7]['id']}/approve", None)]
    assert [toast.value for toast in page.toast] == ["Q8 approved."]
    assert any("40 / 40 approved" in text.value for text in page.markdown)

    click(page, "Publish test")

    assert api.writes()[-1] == ("POST", f"tests/{TEST_ID}/publish", None)
    assert any("published" in text.value for text in page.success)
    assert not {"Approve", "Reject", "Publish test", "Save edits"} & {
        button.label for button in page.button
    }


def test_reviewer_rejects_with_a_reason_and_the_question_moves_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api = FakeAdminApi([make_detail(1), make_detail(2)])
    page = open_reading(monkeypatch, api)
    picker(page, "Question").set_value(make_detail(2)["id"]).run()
    picker(page, "Reject reason").set_value("ambiguous").run()

    click(page, "Reject")

    assert api.writes() == [
        ("POST", f"questions/{make_detail(2)['id']}/reject", {"reason": "ambiguous"})
    ]
    assert picker(page, "Question").options[0] == "Q2 | Passage 1 | rejected | ambiguous"


def test_reviewer_edits_the_quote_and_sees_the_new_state(monkeypatch: pytest.MonkeyPatch) -> None:
    api = FakeAdminApi([make_detail(1, validation=failed("ambiguous"))])
    page = open_reading(monkeypatch, api)
    next(area for area in page.text_area if "quote" in area.label).set_value("old crane")

    click(page, "Save edits")

    evidence = {"paragraph": "A", "quote": "old crane", "role": "supports"}
    assert api.writes() == [("PATCH", f"questions/{make_detail(1)['id']}", {"evidence": evidence})]
    assert "painted the <mark>old crane</mark> before" in page_html(page)
    assert picker(page, "Question").options == ["Q1 | Passage 1 | validated"]


def test_a_refused_approval_shows_the_api_message(monkeypatch: pytest.MonkeyPatch) -> None:
    page = open_reading(
        monkeypatch, FakeAdminApi([make_detail(1, validation=failed("solver_mismatch"))])
    )

    click(page, "Approve")

    assert any("Refused by the API." in error.value for error in page.error)
    assert any("validator report has failed" in caption.value for caption in page.caption)


def test_details_are_loaded_once_and_the_open_question_is_always_fresh(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api = FakeAdminApi([make_detail(number) for number in range(1, 6)])
    page = open_reading(monkeypatch, api)
    # Another reviewer changes the open question and approves a different one.
    api.details[make_detail(1)["id"]]["distractor_note"] = "Changed by a colleague."
    api.details[make_detail(4)["id"]]["status"] = "approved"
    api.calls.clear()

    page.run()

    assert [call[1] for call in api.calls] == [
        "questions?module=reading",
        f"questions/{make_detail(4)['id']}",
        f"questions/{make_detail(1)['id']}",
    ]
    assert "Changed by a colleague." in page_html(page)
