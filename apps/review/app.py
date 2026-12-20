"""Internal Streamlit review tool for the Listening question bank (L-18).

Reviewers see the queue, the private key/evidence/validator report and a transcript window,
can play the audio three seconds before the evidence, edit a question, approve or reject it,
and publish a test once all 40 questions are approved. The tool talks to the admin API only;
it never opens a database connection.

Run with ``REVIEW_API_URL`` and ``ADMIN_API_KEY`` set. The API also needs
``AUDIO_URL_SECRET``: the detail endpoints sign a short-lived audio URL for the player.
"""

from __future__ import annotations

import html
import json
import os
from collections.abc import Mapping, Sequence
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin
from urllib.request import Request, urlopen

import streamlit as st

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


class ReviewApiError(RuntimeError):
    """The API rejected a request or could not be reached."""


class ReviewClient(Protocol):
    base_url: str

    def list_questions(
        self, status: str | None = None, test_id: str | None = None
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
        self, status: str | None = None, test_id: str | None = None
    ) -> list[dict[str, Any]]:
        query = urlencode(
            {key: value for key, value in (("status", status), ("test_id", test_id)) if value}
        )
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


def main() -> None:
    st.set_page_config(page_title="Listening question review", layout="wide")
    st.title("Listening question review")
    base_url = os.environ.get("REVIEW_API_URL", "http://localhost:8000").strip()
    admin_key = os.environ.get("ADMIN_API_KEY", "").strip()
    if not admin_key:
        st.error("Set ADMIN_API_KEY before opening the review tool.")
        return
    client = HttpReviewClient(base_url, admin_key)
    render_queue(st, client)


if __name__ == "__main__":
    main()
