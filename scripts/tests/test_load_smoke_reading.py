"""Tests for the Reading load smoke script. No server or database is needed."""

import json
from collections import Counter
from collections.abc import Callable
from typing import Any

import httpx
import load_smoke_reading as load
import pytest

TEST_ID = "9d012e66-9932-5161-8704-58cd8c14fc3e"
SECTIONS = [
    {
        "section_no": 1,
        "groups": [
            {
                "options": [{"key": "TRUE", "text": "TRUE"}, {"key": "FALSE", "text": "FALSE"}],
                "questions": [{"id": "q1"}, {"id": "q2"}, {"id": "q3"}],
            }
        ],
    },
    {"section_no": 2, "groups": [{"options": None, "questions": [{"id": "q4"}]}]},
]


class FakeApi:
    """The endpoints the script calls, with switches for the failures it must report."""

    def __init__(self, **overrides: Callable[[httpx.Request], httpx.Response]) -> None:
        self.overrides = overrides
        self.calls: Counter[str] = Counter()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        name = self.name(request)
        self.calls[name] += 1
        if name in self.overrides:
            return self.overrides[name](request)
        return httpx.Response(200, json=self.body(name, request))

    @staticmethod
    def name(request: httpx.Request) -> str:
        path = request.url.path.removeprefix("/api/v1")
        if path.startswith("/auth/"):
            return path.removeprefix("/auth/")
        if path == "/tests":
            return "catalog"
        if path == "/attempts":
            return "start"
        if path.endswith("/answers"):
            return "autosave"
        return "submit" if path.endswith("/submit") else "state"

    @staticmethod
    def body(name: str, request: httpx.Request) -> Any:
        if name == "register":
            return {"id": "u1"}
        if name == "login":
            return {"access_token": "token"}
        if name == "catalog":
            return [{"id": TEST_ID, "module": "reading"}]
        if name == "autosave":
            return json.loads(request.content)["answers"]
        if name == "submit":
            return {"raw_score": 0}
        return {"id": "attempt-1", "sections": SECTIONS}


def run(api: FakeApi, *, users: int = 2, rounds: int = 3) -> list[load.Sample]:
    transport = httpx.MockTransport(api)
    return load.run_load(
        "http://localhost:8000",
        users=users,
        rounds=rounds,
        test_id=TEST_ID,
        transport=transport,
        sleep=lambda _: None,
    )


@pytest.mark.parametrize("url", ["http://localhost:8000", "http://127.0.0.1:8000/", "http://[::1]"])
def test_local_url_accepts_loopback(url: str) -> None:
    assert load.local_url(url) == url.rstrip("/")


@pytest.mark.parametrize(
    "url",
    [
        "https://ielts.example.com",
        "http://localhost.example.com",
        "http://localhost@example.com",
        "http://10.0.0.5:8000",
        "localhost:8000",
    ],
)
def test_local_url_rejects_every_other_host(url: str) -> None:
    with pytest.raises(ValueError, match="local"):
        load.local_url(url)


def test_answer_batches_make_one_valid_batch_per_passage() -> None:
    assert load.answer_batches({"sections": SECTIONS}) == [
        [
            {"question_id": "q1", "response": {"choice": "TRUE"}},
            {"question_id": "q2", "response": {"choice": "FALSE"}},
            {"question_id": "q3", "response": {"choice": "TRUE"}},
        ],
        [{"question_id": "q4", "response": {"text": "sample"}}],
    ]


def test_summarize_reports_percentiles_of_successes_and_counts_errors() -> None:
    samples = [load.Sample("catalog", float(ms)) for ms in range(1, 102)]
    samples.append(load.Sample("catalog", 30_000.0, "ReadTimeout"))
    [row] = load.summarize(samples)
    assert (row.endpoint, row.requests, row.errors) == ("catalog", 102, 1)
    assert (row.p50_ms, row.p95_ms) == (51.0, 96.0)


def test_summarize_handles_one_success_and_none() -> None:
    rows = load.summarize([load.Sample("a", 7.0), load.Sample("b", 1.0, "HTTP 500")])
    assert (rows[0].p50_ms, rows[0].p95_ms) == (7.0, 7.0)
    assert (rows[1].p50_ms, rows[1].p95_ms) == (None, None)


def test_markdown_names_only_endpoints_above_the_limit() -> None:
    text = load.markdown([load.Row("fast", 1, 0, 1.0, 500.0), load.Row("slow", 1, 1, 400.0, 500.1)])
    assert "| slow | 1 | 1 | 400.0 | 500.1 |" in text
    assert text.splitlines()[-1] == "Above 500 ms at p95: slow"


def test_run_load_calls_every_endpoint_for_each_user_and_round() -> None:
    api = FakeApi()
    samples = run(api)
    assert all(sample.error is None for sample in samples)
    assert Counter(sample.endpoint for sample in samples) == {
        load.CATALOG: 6,
        load.START: 6,
        load.STATE: 6,
        load.AUTOSAVE: 12,
        load.SUBMIT: 6,
    }
    assert api.calls["register"] == api.calls["login"] == 2


def test_run_load_waits_when_sign_up_is_rate_limited() -> None:
    responses = iter([httpx.Response(429, headers={"Retry-After": "60"})])
    waits: list[float] = []

    def register(_: httpx.Request) -> httpx.Response:
        return next(responses, httpx.Response(200, json={"id": "u1"}))

    load.run_load(
        "http://localhost:8000",
        users=1,
        rounds=1,
        test_id=TEST_ID,
        transport=httpx.MockTransport(FakeApi(register=register)),
        sleep=waits.append,
    )
    assert waits == [60.0]


def test_run_load_counts_http_errors_and_keeps_going() -> None:
    api = FakeApi(submit=lambda _: httpx.Response(500))
    samples = run(api)
    errors = [sample for sample in samples if sample.error]
    assert [(s.endpoint, s.error) for s in errors] == [(load.SUBMIT, "HTTP 500")] * 6


def test_run_load_counts_a_timeout_as_an_error() -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    samples = run(FakeApi(state=slow), users=1, rounds=1)
    assert [s.error for s in samples if s.endpoint == load.STATE] == ["ReadTimeout"]
    assert not [s for s in samples if s.endpoint == load.AUTOSAVE]


def test_run_load_counts_a_wrong_body_as_an_error() -> None:
    samples = run(FakeApi(autosave=lambda _: httpx.Response(200, json=[])), users=1, rounds=1)
    assert {s.error for s in samples if s.endpoint == load.AUTOSAVE} == {"unexpected body"}


def test_main_rejects_a_remote_host_before_any_request(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        load.main(["--base-url", "https://ielts.example.com"])
    assert "local" in capsys.readouterr().err
