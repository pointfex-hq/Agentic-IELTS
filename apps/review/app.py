"""Internal Streamlit review tool for the Listening (L-18) and Reading (R-39) question banks.

Reviewers see the queue, the private key/evidence/validator report and a transcript window,
can play the audio three seconds before the evidence, edit a question, approve or reject it,
and publish a test once all 40 questions are approved. Reading mode shows passage paragraphs
with the evidence highlighted instead of audio. The tool talks to the admin API only; it never
opens a database connection.

Run with ``REVIEW_API_URL`` and ``ADMIN_API_KEY`` set. The API also needs
``AUDIO_URL_SECRET``: the detail endpoints sign a short-lived audio URL for the player.
"""

from __future__ import annotations

import html
import json
import os
from collections.abc import Callable, Iterable, Mapping, Sequence
from itertools import groupby
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin
from urllib.request import Request, urlopen

import streamlit as st

from listening_core.schemas.question_bank import TEMPLATE_PLACEHOLDER

# Fixed reviewer reasons: the admin API's AdminRejectReason list (docs/api/openapi.json),
# also documented in docs/review/reject_reasons.md. A test keeps the three identical.
REJECT_REASONS = (
    "solver_mismatch",
    "ambiguous",
    "evidence_not_found",
    "answer_violates_word_limit",
    "copies_transcript",
    "duplicate_answer_in_group",
    "option_balance",
)
STATUS_FILTERS = ("all", "draft", "validated", "approved", "rejected")
REQUEST_TIMEOUT_S = 30
# The question picker has its own key, so a decision that relabels a queue row does not
# reset the picker to the first question. The notice is shown after the reload that
# follows a decision, so the page never shows the status from before it.
QUESTION_KEY = "review_question"
NOTICE_KEY = "review_notice"

MODULE_KEY = "review_module"
MODULES = ("Listening", "Reading")
READING_QUESTION_KEY = "review_reading_question"
READING_DETAILS_KEY = "review_reading_details"
READING_QUESTIONS = 40
# Validator codes a reviewer should look at first, most dangerous first.
FIRST_VERDICTS = ("tfng_disagreement", "ambiguous")
EVIDENCE_ROLES = ("supports", "contradicts", "anchor")
READING_CHECKLIST = (
    "The answer is unambiguous: no other answer can be defended.",
    "The highlighted evidence supports the key.",
    "The wording is original and does not copy the passage.",
    "NOT GIVEN: check every text in the passage to confirm the information is absent.",
)
PARTIAL_PASSAGE_NOTE = (
    "Full passage unavailable. Only evidence paragraphs are shown. "
    "Do not approve until you can check the entire passage."
)


class ReviewApiError(RuntimeError):
    """The API rejected a request or could not be reached."""


class ReviewClient(Protocol):
    base_url: str

    def list_questions(
        self,
        status: str | None = None,
        test_id: str | None = None,
        module: str | None = None,
    ) -> list[dict[str, Any]]: ...

    def get_question(self, question_id: str) -> dict[str, Any]: ...

    def patch_question(self, question_id: str, patch: Mapping[str, Any]) -> dict[str, Any]: ...

    def approve(self, question_id: str) -> dict[str, Any]: ...

    def reject(self, question_id: str, reason: str) -> dict[str, Any]: ...

    def publish(self, test_id: str) -> dict[str, Any]: ...


class HttpReviewClient:
    """Small JSON client for the admin API (standard library only)."""

    def __init__(self, base_url: str, admin_key: str) -> None:
        self.base_url = base_url.rstrip("/")
        self._admin_key = admin_key

    def list_questions(
        self,
        status: str | None = None,
        test_id: str | None = None,
        module: str | None = None,
    ) -> list[dict[str, Any]]:
        filters = (("status", status), ("test_id", test_id), ("module", module))
        query = urlencode({key: value for key, value in filters if value})
        path = f"/api/v1/admin/questions{'?' + query if query else ''}"
        return _as_list(self._request("GET", path))

    def get_question(self, question_id: str) -> dict[str, Any]:
        return _as_dict(self._request("GET", f"/api/v1/admin/questions/{question_id}"))

    def patch_question(self, question_id: str, patch: Mapping[str, Any]) -> dict[str, Any]:
        return _as_dict(
            self._request("PATCH", f"/api/v1/admin/questions/{question_id}", dict(patch))
        )

    def approve(self, question_id: str) -> dict[str, Any]:
        return _as_dict(self._request("POST", f"/api/v1/admin/questions/{question_id}/approve"))

    def reject(self, question_id: str, reason: str) -> dict[str, Any]:
        return _as_dict(
            self._request(
                "POST", f"/api/v1/admin/questions/{question_id}/reject", {"reason": reason}
            )
        )

    def publish(self, test_id: str) -> dict[str, Any]:
        return _as_dict(self._request("POST", f"/api/v1/admin/tests/{test_id}/publish"))

    def _request(self, method: str, path: str, payload: Mapping[str, Any] | None = None) -> Any:
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = Request(self.base_url + path, data=data, method=method)
        request.add_header("X-Admin-Key", self._admin_key)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with urlopen(request, timeout=REQUEST_TIMEOUT_S) as response:
                body = response.read().decode("utf-8")
        except HTTPError as exc:
            raise ReviewApiError(_http_error_message(exc)) from exc
        except URLError as exc:
            raise ReviewApiError(f"Cannot reach the API at {self.base_url}: {exc.reason}") from exc
        return json.loads(body) if body else None


def _as_list(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise ReviewApiError("The API returned an unexpected queue payload.")
    return [item for item in value if isinstance(item, dict)]


def _as_dict(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ReviewApiError("The API returned an unexpected question payload.")
    return value


def _http_error_message(exc: HTTPError) -> str:
    try:
        payload = json.loads(exc.read().decode("utf-8"))
        message = payload["error"]["message"]
    except (ValueError, KeyError, TypeError):
        message = exc.reason or f"HTTP {exc.code}"
    return f"API error: {message}"


# ------------------------------------------------------------------ rendering helpers


def prompt_summary(prompt: Mapping[str, Any]) -> str:
    """Render a prompt dict (``label``/``stem``/``item``) as readable text."""
    values = [str(value) for value in prompt.values() if isinstance(value, str)]
    return " ".join(values) if values else json.dumps(prompt, sort_keys=True)


def format_answer(answer: str | list[str]) -> str:
    if isinstance(answer, list):
        return " / ".join(answer)
    return answer


def highlight_quote(text: str, quote: str) -> str:
    """HTML-escape ``text`` and wrap the first case-insensitive ``quote`` in ``<mark>``."""
    if not quote:
        return html.escape(text)
    index = text.casefold().find(quote.casefold())
    if index < 0:
        return html.escape(text)
    end = index + len(quote)
    return (
        html.escape(text[:index])
        + "<mark>"
        + html.escape(text[index:end])
        + "</mark>"
        + html.escape(text[end:])
    )


def transcript_html(lines: list[Mapping[str, Any]], quote: str) -> str:
    parts = []
    for line in lines:
        timestamp = _timestamp(float(line["start_s"]))
        parts.append(
            f"<p><strong>{html.escape(str(line['speaker']))}</strong> "
            f"<span>{timestamp}</span><br>{highlight_quote(str(line['text']), quote)}</p>"
        )
    return "".join(parts)


def _timestamp(seconds: float) -> str:
    minutes, remainder = divmod(max(0, int(seconds)), 60)
    return f"{minutes:02d}:{remainder:02d}"


def audio_player_html(url: str, start_s: float) -> str:
    """An HTML5 player that seeks to ``start_s`` when metadata loads."""
    return (
        f'<audio controls preload="metadata" src="{html.escape(url, quote=True)}" '
        f'onloadedmetadata="this.currentTime={start_s:.2f};">'
        "</audio>"
        f"<p>Starts at {_timestamp(start_s)} (3 s before the evidence).</p>"
    )


def word_limit_text(limit: Mapping[str, Any]) -> str:
    number = " and/or a number" if limit.get("allow_number") else ""
    return f"Stored word limit: {limit['max_words']} word(s){number}"


def absolute_audio_url(base_url: str, url: str | None) -> str | None:
    if not url:
        return None
    if url.startswith(("http://", "https://")):
        return url
    return urljoin(base_url.rstrip("/") + "/", url.lstrip("/"))


# ------------------------------------------------------------------ pages


def render_progress(st_ui: Any, rows: Sequence[Mapping[str, Any]]) -> None:
    """One approved/total counter per test, from the unfiltered queue."""
    totals: dict[str, dict[str, Any]] = {}
    for row in rows:
        entry = totals.setdefault(
            str(row["test_id"]), {"title": row["test_title"], "approved": 0, "total": 0}
        )
        entry["total"] += 1
        if row["status"] == "approved":
            entry["approved"] += 1
    for entry in totals.values():
        st_ui.sidebar.caption(
            f"**{entry['title']}** - {entry['approved']}/{entry['total']} approved"
        )


def render_queue(st_ui: Any, client: ReviewClient) -> None:
    """Queue with status/test filters, progress counters and the selected question."""
    st_ui.sidebar.header("Filters")
    status = st_ui.sidebar.selectbox("Status", STATUS_FILTERS)
    test_id = st_ui.sidebar.text_input("Test id (optional)").strip() or None
    try:
        all_rows = client.list_questions()
        filtered = (
            all_rows
            if status == "all" and test_id is None
            else client.list_questions(None if status == "all" else status, test_id)
        )
    except ReviewApiError as exc:
        st_ui.error(str(exc))
        return

    render_progress(st_ui, all_rows)
    notice = st_ui.session_state.pop(NOTICE_KEY, None)
    if notice:
        st_ui.toast(notice)
    if not filtered:
        st_ui.info("No questions match this filter.")
        return

    labels = {
        f"{row['test_title']} | Q{row['number']} | {row['status']} | {str(row['id'])[:8]}": str(
            row["id"]
        )
        for row in filtered
    }
    selected = st_ui.selectbox(
        "Question",
        list(labels.values()),
        format_func=lambda question_id: next(
            label for label, value in labels.items() if value == question_id
        ),
        key=QUESTION_KEY,
    )
    try:
        detail = client.get_question(selected)
    except ReviewApiError as exc:
        st_ui.error(str(exc))
        return
    render_detail(st_ui, client, detail)


def render_detail(st_ui: Any, client: ReviewClient, detail: Mapping[str, Any]) -> None:
    """Everything a reviewer needs: context, key, evidence, transcript, audio, actions."""
    st_ui.subheader(
        f"{detail['test_title']} | Section {detail['section_no']} | Q{detail['number']}"
    )
    st_ui.caption(
        f"Status: **{detail['status']}** | Test: **{detail['test_status']}** | "
        f"Type: `{detail['type']}` | Difficulty: {detail['difficulty']}/5"
    )
    group = detail["group"]
    st_ui.markdown(f"**Instructions:** {group['instructions']}")
    if group.get("word_limit"):
        st_ui.caption(word_limit_text(group["word_limit"]))
    if group.get("template"):
        st_ui.markdown("**Template:**")
        st_ui.text(str(group["template"]))
    if group.get("image_key"):
        st_ui.caption(f"Image key: `{group['image_key']}` (the tool does not show the image)")
    st_ui.markdown(f"**Prompt:** {prompt_summary(detail['prompt'])}")

    options = group.get("options") or []
    if options:
        st_ui.markdown("**Options:**")
        for option in options:
            st_ui.markdown(f"- **{option['key']}.** {option['text']}")

    st_ui.markdown(f"**Key:** `{format_answer(detail['correct_answer'])}`")
    accepted = detail.get("accepted_answers") or []
    st_ui.markdown(f"**Accepted variants:** {', '.join(accepted) if accepted else '-'}")

    if detail.get("distractor_note"):
        st_ui.markdown(f"**Distractor note:** {detail['distractor_note']}")

    if detail.get("reject_reason"):
        st_ui.warning(f"Rejected: {detail['reject_reason']}")

    validation = detail.get("validation")
    if validation:
        st_ui.markdown("**Validator report:**")
        st_ui.json(validation)
    else:
        st_ui.caption("No validator report stored for this question.")

    evidence = detail["evidence"]
    st_ui.markdown(
        f"**Evidence:** {float(evidence['start_s']):.1f}s-{float(evidence['end_s']):.1f}s - "
        f'"{evidence["quote"]}"'
    )

    audio_url = absolute_audio_url(client.base_url, detail.get("audio_url"))
    if audio_url:
        st_ui.components.v1.html(
            audio_player_html(audio_url, float(detail["audio_start_s"])), height=120
        )
    else:
        st_ui.caption("No signed audio URL available.")

    st_ui.markdown("**Transcript window:**")
    st_ui.components.v1.html(
        transcript_html(list(detail.get("transcript") or []), str(evidence["quote"])),
        height=300,
    )

    _render_edit_form(st_ui, client, detail)
    _render_decisions(st_ui, client, detail)


def _render_edit_form(st_ui: Any, client: ReviewClient, detail: Mapping[str, Any]) -> None:
    question_id = str(detail["id"])
    with st_ui.form(f"edit-{question_id}"):
        st_ui.markdown("### Edit")
        prompt_text = st_ui.text_area(
            "Prompt (JSON)", json.dumps(detail["prompt"], indent=2, sort_keys=True)
        )
        answer = detail["correct_answer"]
        key_text = st_ui.text_input("Correct answer", format_answer(answer))
        accepted_text = st_ui.text_area(
            "Accepted answers (one per line)", "\n".join(detail.get("accepted_answers") or [])
        )
        group = detail["group"]
        options_text = ""
        if group.get("options") is not None:
            options_text = st_ui.text_area(
                "Options (JSON)", json.dumps(group["options"], indent=2, sort_keys=True)
            )
        submitted = st_ui.form_submit_button("Save edits")

    if not submitted:
        return
    try:
        patch: dict[str, Any] = {
            "prompt": _parse_prompt(prompt_text),
            "correct_answer": _parse_answer(key_text, isinstance(answer, list)),
            "accepted_answers": [
                line.strip() for line in accepted_text.splitlines() if line.strip()
            ],
        }
        if group.get("options") is not None:
            patch["options"] = _parse_options(options_text)
        client.patch_question(question_id, patch)
    except (ReviewApiError, ValueError) as exc:
        st_ui.error(str(exc))
        return
    _reload(st_ui, f"Q{detail['number']} saved. It is validated again and needs a new approval.")


def _render_decisions(st_ui: Any, client: ReviewClient, detail: Mapping[str, Any]) -> None:
    question_id = str(detail["id"])
    number = detail["number"]
    st_ui.markdown("### Decision")
    if st_ui.button("Approve", key=f"approve-{question_id}"):
        try:
            client.approve(question_id)
        except ReviewApiError as exc:
            st_ui.error(str(exc))
        else:
            _reload(st_ui, f"Q{number} approved.")

    reason = st_ui.selectbox("Reject reason", REJECT_REASONS, key=f"reason-{question_id}")
    if st_ui.button("Reject", key=f"reject-{question_id}"):
        try:
            client.reject(question_id, reason)
        except ReviewApiError as exc:
            st_ui.error(str(exc))
        else:
            _reload(st_ui, f"Q{number} rejected: {reason}.")

    if detail["test_status"] != "published" and st_ui.button(
        "Publish test", key=f"publish-{question_id}"
    ):
        try:
            client.publish(str(detail["test_id"]))
        except ReviewApiError as exc:
            st_ui.error(str(exc))
        else:
            _reload(st_ui, f"{detail['test_title']} published.")


def _reload(st_ui: Any, notice: str) -> None:
    """Rerun the page so status, counters and fields come from the API again."""
    st_ui.session_state[NOTICE_KEY] = notice
    st_ui.rerun()


def _parse_prompt(text: str) -> dict[str, Any]:
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("Prompt must be a JSON object.")
    return value


def _parse_answer(text: str, was_list: bool) -> str | list[str]:
    value = text.strip()
    if not value:
        raise ValueError("Correct answer cannot be empty.")
    if was_list:
        return [part.strip() for part in value.split("/") if part.strip()]
    return value


def _parse_options(text: str) -> list[dict[str, Any]]:
    value = json.loads(text)
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise ValueError("Options must be a JSON list of {key, text} objects.")
    return value


# ------------------------------------------------------------------ Reading (R-39)
#
# Passage text, quotes, notes and options are content, not markup. They reach the page only
# through the ``*_html`` builders below, which escape everything, never through ``markdown``.


def verdict_codes(detail: Mapping[str, Any]) -> set[str]:
    """Reason codes of the stored validator report, plus the reviewer's reject reason."""
    report = detail.get("validation") or {}
    reasons = report.get("reasons") if isinstance(report, Mapping) else None
    codes = {
        str(reason.get("code")) if isinstance(reason, Mapping) else str(reason)
        for reason in (reasons if isinstance(reasons, list) else [])
    }
    if detail.get("reject_reason"):
        codes.add(str(detail["reject_reason"]))
    return codes


def sort_reading_queue(
    rows: Sequence[Mapping[str, Any]], details: Mapping[str, Mapping[str, Any]]
) -> list[Mapping[str, Any]]:
    """Questions with a ``FIRST_VERDICTS`` code first, in that order, then by number."""

    def rank(row: Mapping[str, Any]) -> tuple[int, int]:
        codes = verdict_codes(details.get(str(row["id"]), {}))
        ranks = [index for index, code in enumerate(FIRST_VERDICTS) if code in codes]
        return (min(ranks, default=len(FIRST_VERDICTS)), int(row["number"]))

    return sorted(rows, key=rank)


def reading_progress(rows: Sequence[Mapping[str, Any]]) -> tuple[int, bool]:
    """Approved questions of one test, and whether that is the full set of 40."""
    approved = sum(1 for row in rows if row["status"] == "approved")
    return approved, approved == len(rows) == READING_QUESTIONS


def highlight_range(text: str, start: int, end: int) -> str:
    """HTML-escape ``text`` and mark ``text[start:end]``, cut to the text's edges."""
    start, end = max(0, start), min(len(text), end)
    if start >= end:
        return html.escape(text)
    return (
        html.escape(text[:start])
        + f"<mark>{html.escape(text[start:end])}</mark>"
        + html.escape(text[end:])
    )


def evidence_problem(evidence: Mapping[str, Any], text: str | None) -> str | None:
    """Why the stored evidence does not match its paragraph (plain text), or ``None``."""
    label, quote = evidence["paragraph"], str(evidence["quote"])
    start, end = int(evidence["start_char"]), int(evidence["end_char"])
    if text is None:
        return f"The passage has no paragraph {label}."
    if quote not in text:
        return f"The quote is not in paragraph {label} word for word, so approval may be refused."
    if start < 0 or end > len(text):
        return f"The stored range {start}-{end} is outside paragraph {label}."
    if text[start:end] != quote:
        return "The highlighted text is not the quote. Learners see the highlighted text."
    return None


def paragraph_html(label: str, text: str, evidence: Mapping[str, Any] | None = None) -> str:
    """One labelled paragraph; ``evidence`` is highlighted when it names this paragraph."""
    body = (
        highlight_range(text, int(evidence["start_char"]), int(evidence["end_char"]))
        if evidence is not None and evidence["paragraph"] == label
        else html.escape(text)
    )
    return f"<p><strong>{html.escape(label)}</strong> {body}</p>"


def passage_paragraphs(
    details: Iterable[Mapping[str, Any]], section_no: int
) -> list[tuple[str, str]]:
    """Fallback for older admin responses without a complete passage."""
    found = {
        str(detail["evidence"]["paragraph"]): str(detail["evidence_paragraph_text"])
        for detail in details
        if detail["section_no"] == section_no and detail.get("evidence_paragraph_text") is not None
    }
    return sorted(found.items(), key=lambda item: (len(item[0]), item[0]))


def passage_html(
    paragraphs: Sequence[tuple[str, str]], evidence: Mapping[str, Any] | None = None
) -> str:
    body = "".join(paragraph_html(label, text, evidence) for label, text in paragraphs)
    return f"<div>{body or '<p>No passage text available.</p>'}</div>"


def _field_html(name: str, value: object) -> str:
    return f"<p><strong>{name}:</strong> {html.escape(str(value))}</p>"


def _render_passage(
    st_ui: Any,
    detail: Mapping[str, Any],
    siblings: Iterable[Mapping[str, Any]],
    *,
    highlight: bool,
) -> dict[str, str]:
    """Render one ordered passage and return every label for the evidence editor."""
    evidence = detail["evidence"] if highlight else None
    passage = detail.get("passage")
    if not passage or not passage.get("texts"):
        st_ui.warning(PARTIAL_PASSAGE_NOTE)
        known = passage_paragraphs(siblings, detail["section_no"])
        st_ui.html(passage_html(known, evidence))
        return dict(known)

    parts = [f"<h4>{html.escape(passage['title'])}</h4>"]
    paragraphs: dict[str, str] = {}
    for text in passage["texts"]:
        if text.get("heading"):
            parts.append(f"<h5>{html.escape(text['heading'])}</h5>")
        for paragraph in text["paragraphs"]:
            label, body = paragraph["label"], paragraph["text"]
            paragraphs[label] = body
            parts.append(paragraph_html(label, body, evidence))
    if glossary := passage.get("glossary"):
        parts.append("<h5>Glossary</h5>")
        parts.extend(_field_html(term, meaning) for term, meaning in glossary.items())
    st_ui.html("".join(parts))
    return paragraphs


def group_html(detail: Mapping[str, Any], numbers: Mapping[str, int]) -> str:
    """What the learner sees for the whole group: instructions, word limit, template, options."""
    group = detail["group"]
    parts = [_field_html("Instructions", group["instructions"])]
    if group.get("word_limit"):
        parts.append(f"<p>{html.escape(word_limit_text(group['word_limit']))}</p>")
    if group.get("template"):
        template = TEMPLATE_PLACEHOLDER.sub(
            lambda match: f"[Q{numbers.get(match.group(1).strip(), '?')}]", str(group["template"])
        )
        parts.append(
            "<p><strong>Template:</strong></p>"
            f'<div style="white-space: pre-wrap">{html.escape(template)}</div>'
        )
    if group.get("image_key"):
        parts.append(_field_html("Image key (image not shown)", group["image_key"]))
    options = group.get("options") or []
    if options:
        items = "".join(
            f"<li><strong>{html.escape(str(option['key']))}</strong> "
            f"{html.escape(str(option['text']))}</li>"
            for option in options
        )
        parts.append(f"<p><strong>Options:</strong></p><ul>{items}</ul>")
    return f"<div>{''.join(parts)}</div>"


def reading_question_html(detail: Mapping[str, Any]) -> str:
    """Question, key, evidence and every stored validation note of one question."""
    evidence = detail["evidence"]
    text = detail.get("evidence_paragraph_text")
    accepted = detail.get("accepted_answers") or []
    parts = [
        f"<h4>Q{int(detail['number'])}. {html.escape(prompt_summary(detail['prompt']))}</h4>",
        _field_html("Status", detail["status"]),
        _field_html("Key", format_answer(detail["correct_answer"])),
        _field_html("Accepted answers", " | ".join(accepted) or "-"),
        _field_html("Evidence role", evidence["role"]),
        _field_html("Evidence quote", evidence["quote"]),
    ]
    problem = evidence_problem(evidence, text)
    if problem:
        parts.append(_field_html("Check the evidence", problem))
    if text is not None:
        parts.append(paragraph_html(str(evidence["paragraph"]), str(text), evidence))
    parts.append(_field_html("Distractor note", detail.get("distractor_note") or "-"))
    if detail.get("reject_reason"):
        parts.append(_field_html("Rejected", detail["reject_reason"]))
    if detail.get("validation"):
        codes = ", ".join(sorted(verdict_codes(detail))) or "none"
        report = json.dumps(detail["validation"], indent=2, ensure_ascii=False)
        parts.append(_field_html("Verdict codes", codes))
        parts.append(
            "<p><strong>Validator report:</strong></p>"
            f'<pre style="white-space: pre-wrap">{html.escape(report)}</pre>'
        )
    else:
        parts.append("<p>No validator report stored for this question.</p>")
    return f"<div>{''.join(parts)}</div>"


def reading_patch(
    detail: Mapping[str, Any],
    paragraphs: Mapping[str, str],
    *,
    answer: str,
    accepted: str,
    paragraph: str,
    quote: str,
    role: str,
) -> dict[str, Any]:
    """Only the fields the reviewer changed; ``ValueError`` explains a refused edit.

    Unchanged evidence is left out: the API would recompute its offsets from the first
    place the quote occurs, which may not be the stored one.
    """
    patch: dict[str, Any] = {}
    new_answer = _parse_answer(answer, isinstance(detail["correct_answer"], list))
    new_accepted = [line.strip() for line in accepted.splitlines() if line.strip()]
    old_accepted = detail.get("accepted_answers") or []
    if answer != format_answer(detail["correct_answer"]):
        patch["correct_answer"] = new_answer
    if new_accepted != old_accepted:
        patch["accepted_answers"] = new_accepted
    if patch and (old_accepted or new_accepted) and new_answer not in new_accepted:
        raise ValueError("The accepted answers must include the correct answer.")

    evidence = detail["evidence"]
    if (paragraph, quote, role) != (evidence["paragraph"], evidence["quote"], evidence["role"]):
        label = paragraph.strip()
        new_quote = quote if quote == evidence["quote"] else quote.strip()
        if not label or not new_quote:
            raise ValueError("The evidence needs a paragraph label and a quote.")
        if label in paragraphs and new_quote not in paragraphs[label]:
            raise ValueError("The quote must match the text of its paragraph exactly.")
        patch["evidence"] = {"paragraph": label, "quote": new_quote, "role": role}
    if not patch:
        raise ValueError("Nothing was changed.")
    return patch


def load_reading_details(
    client: ReviewClient, rows: Sequence[Mapping[str, Any]], cache: dict[str, dict[str, Any]]
) -> list[str]:
    """Fill ``cache`` with the detail of every row; return one message per failed question.

    Queue rows carry no validator report or passage text, so the queue order and the
    passage need the detail of each question. A cached detail is reused until the status
    of its queue row changes.
    """
    problems = []
    for row in rows:
        question_id = str(row["id"])
        if cache.get(question_id, {}).get("status") == row["status"]:
            continue
        cache.pop(question_id, None)
        try:
            cache[question_id] = client.get_question(question_id)
        except ReviewApiError as exc:
            problems.append(f"Q{row['number']} could not be loaded. {exc}")
    return problems


def render_reading(st_ui: Any, client: ReviewClient) -> None:
    """Reading mode: one test, its progress, the review queue and the whole test."""
    try:
        all_rows = client.list_questions(module="reading")
    except ReviewApiError as exc:
        st_ui.error(str(exc))
        return
    notice = st_ui.session_state.pop(NOTICE_KEY, None)
    if notice:
        st_ui.toast(notice)
    if not all_rows:
        st_ui.info("There are no Reading questions to review.")
        return

    render_progress(st_ui, all_rows)
    titles = {str(row["test_id"]): str(row["test_title"]) for row in all_rows}
    test_id = st_ui.sidebar.selectbox(
        "Reading test",
        list(titles),
        format_func=lambda value: f"{titles[value]} | {value[:8]}",
        key="review_reading_test",
    )
    status = st_ui.sidebar.selectbox("Status", STATUS_FILTERS, key="review_reading_status")
    caches = st_ui.session_state.setdefault(READING_DETAILS_KEY, {})
    if st_ui.sidebar.button("Reload this test", key="review_reading_reload"):
        caches.pop(test_id, None)
    details: dict[str, dict[str, Any]] = caches.setdefault(test_id, {})

    rows = [row for row in all_rows if str(row["test_id"]) == test_id]
    with st_ui.spinner("Loading the test..."):
        problems = load_reading_details(client, rows, details)
    for problem in problems:
        st_ui.error(problem)

    _render_reading_header(st_ui, client, titles[test_id], test_id, rows)
    queue_tab, test_tab = st_ui.tabs(["Review queue", "Whole test"])
    with queue_tab:
        shown = [row for row in rows if status in ("all", row["status"])]
        _render_reading_queue(st_ui, client, sort_reading_queue(shown, details), details)
    with test_tab:
        _render_reading_test(st_ui, details)


def _render_reading_header(
    st_ui: Any,
    client: ReviewClient,
    title: str,
    test_id: str,
    rows: Sequence[Mapping[str, Any]],
) -> None:
    approved, complete = reading_progress(rows)
    st_ui.html(f"<h3>{html.escape(title)}</h3>")
    st_ui.markdown(f"**Progress:** {approved} / {READING_QUESTIONS} approved")
    if len(rows) != READING_QUESTIONS:
        st_ui.warning(f"This test has {len(rows)} questions, not {READING_QUESTIONS}.")
    with st_ui.expander("Reviewer checklist", expanded=True):
        st_ui.markdown("\n".join(f"- {item}" for item in READING_CHECKLIST))
    details = st_ui.session_state[READING_DETAILS_KEY][test_id].values()
    if any(detail["test_status"] == "published" for detail in details):
        st_ui.success("This test is published. Its questions can no longer be changed.")
    elif st_ui.button("Publish test", key=f"publish-{test_id}", disabled=not complete):
        _reading_action(
            st_ui, lambda: client.publish(test_id), test_id, None, "The test is published."
        )


def _render_reading_queue(
    st_ui: Any,
    client: ReviewClient,
    queue: Sequence[Mapping[str, Any]],
    details: dict[str, dict[str, Any]],
) -> None:
    if not queue:
        st_ui.info("No questions match this filter.")
        return
    labels = {}
    for row in queue:
        codes = verdict_codes(details.get(str(row["id"]), {}))
        flags = "".join(f" | {code}" for code in FIRST_VERDICTS if code in codes)
        labels[str(row["id"])] = (
            f"Q{row['number']} | Passage {row['section_no']} | {row['status']}{flags}"
        )
    selected = st_ui.selectbox(
        "Question", list(labels), format_func=labels.__getitem__, key=READING_QUESTION_KEY
    )
    try:
        # Always fresh: a decision must be about what the API stores now, not the cache.
        detail = details[selected] = client.get_question(selected)
    except ReviewApiError as exc:
        st_ui.error(str(exc))
        return

    passage_column, question_column = st_ui.columns(2)
    with passage_column:
        st_ui.markdown(f"**Passage {detail['section_no']}**")
        paragraphs = _render_passage(st_ui, detail, details.values(), highlight=True)
    with question_column:
        st_ui.caption(f"Type: `{detail['type']}` | Difficulty: {detail['difficulty']}/5")
        st_ui.html(group_html(detail, _question_numbers(details)))
        st_ui.html(reading_question_html(detail))
        if detail["test_status"] != "published":
            _render_reading_decisions(st_ui, client, detail)
            _render_reading_edit_form(st_ui, client, detail, paragraphs)


def _question_numbers(details: Mapping[str, Mapping[str, Any]]) -> dict[str, int]:
    return {question_id: int(detail["number"]) for question_id, detail in details.items()}


def _render_reading_test(st_ui: Any, details: Mapping[str, Mapping[str, Any]]) -> None:
    """Read-only view: each passage, then its groups with every question."""
    numbers = _question_numbers(details)
    ordered = sorted(details.values(), key=lambda d: (d["section_no"], d["number"]))
    for section_no, section in groupby(ordered, key=lambda d: d["section_no"]):
        questions = list(section)
        st_ui.subheader(f"Passage {section_no}")
        _render_passage(st_ui, questions[0], questions, highlight=False)
        for _group_id, members in groupby(questions, key=lambda d: d["group_id"]):
            group = list(members)
            st_ui.markdown(
                f"**Questions {group[0]['number']}-{group[-1]['number']}** (`{group[0]['type']}`)"
            )
            st_ui.html(group_html(group[0], numbers))
            st_ui.html("".join(reading_question_html(detail) for detail in group))


def _render_reading_decisions(st_ui: Any, client: ReviewClient, detail: Mapping[str, Any]) -> None:
    question_id, test_id = str(detail["id"]), str(detail["test_id"])
    number = detail["number"]
    report = detail.get("validation") or {}
    st_ui.markdown("### Decision")
    if report.get("error") or report.get("passed") is False:
        st_ui.caption(
            "The API refuses approval because the validator report has failed. "
            "Correct the question below, or reject it."
        )
    if st_ui.button("Approve", key=f"approve-{question_id}"):
        _reading_action(
            st_ui,
            lambda: client.approve(question_id),
            test_id,
            question_id,
            f"Q{number} approved.",
        )
    reason = st_ui.selectbox("Reject reason", REJECT_REASONS, key=f"reason-{question_id}")
    if st_ui.button("Reject", key=f"reject-{question_id}"):
        _reading_action(
            st_ui,
            lambda: client.reject(question_id, reason),
            test_id,
            question_id,
            f"Q{number} rejected: {reason}.",
        )


def _render_reading_edit_form(
    st_ui: Any,
    client: ReviewClient,
    detail: Mapping[str, Any],
    paragraphs: Mapping[str, str],
) -> None:
    question_id = str(detail["id"])
    evidence = detail["evidence"]
    with st_ui.form(f"edit-{question_id}"):
        st_ui.markdown("### Edit")
        answer = st_ui.text_input("Correct answer", format_answer(detail["correct_answer"]))
        accepted = st_ui.text_area(
            "Accepted answers (one per line)", "\n".join(detail.get("accepted_answers") or [])
        )
        paragraph = st_ui.text_input("Evidence paragraph", evidence["paragraph"])
        quote = st_ui.text_area("Evidence quote (exact text)", evidence["quote"])
        role = st_ui.selectbox(
            "Evidence role", EVIDENCE_ROLES, index=EVIDENCE_ROLES.index(evidence["role"])
        )
        submitted = st_ui.form_submit_button("Save edits")
    if not submitted:
        return
    try:
        patch = reading_patch(
            detail,
            paragraphs,
            answer=answer,
            accepted=accepted,
            paragraph=paragraph,
            quote=quote,
            role=role,
        )
    except ValueError as exc:
        st_ui.error(str(exc))
        return
    _reading_action(
        st_ui,
        lambda: client.patch_question(question_id, patch),
        str(detail["test_id"]),
        question_id,
        f"Q{detail['number']} saved. Its validator report was cleared; it needs a new approval.",
    )


def _reading_action(
    st_ui: Any,
    call: Callable[[], object],
    test_id: str,
    question_id: str | None,
    notice: str,
) -> None:
    """Send one change, forget the cached details it touched and reload the page."""
    try:
        call()
    except ReviewApiError as exc:
        st_ui.error(str(exc))
        return
    cache = st_ui.session_state[READING_DETAILS_KEY][test_id]
    if question_id is None:
        cache.clear()
    else:
        cache.pop(question_id, None)
    _reload(st_ui, notice)


def main() -> None:
    title = f"{st.session_state.get(MODULE_KEY, MODULES[0])} question review"
    st.set_page_config(page_title=title, layout="wide")
    st.title(title)
    base_url = os.environ.get("REVIEW_API_URL", "http://localhost:8000").strip()
    admin_key = os.environ.get("ADMIN_API_KEY", "").strip()
    if not admin_key:
        st.error("Set ADMIN_API_KEY before opening the review tool.")
        return
    client = HttpReviewClient(base_url, admin_key)
    if st.sidebar.radio("Module", MODULES, key=MODULE_KEY) == "Reading":
        render_reading(st, client)
    else:
        render_queue(st, client)


if __name__ == "__main__":
    main()
