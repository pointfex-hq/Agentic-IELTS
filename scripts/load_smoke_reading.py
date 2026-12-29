"""Light load smoke test for the Reading endpoints of a local API (R-49).

Every simulated learner signs up, then repeats this for each round: catalog, start an attempt,
read its state, autosave one batch per passage, submit. A learner sends one request at a time,
so the number of users is also the highest number of simultaneous requests.

    uv run python scripts/load_smoke_reading.py --users 20 --rounds 3

It creates accounts and attempts, so use a disposable database seeded with scripts/seed_e2e.py.
Leave LLM_PROVIDER empty in the API: each submit starts a feedback job. The script refuses any
host that is not this machine.
"""

import argparse
import os
import platform
import statistics
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid4, uuid5

import httpx

FIXTURE_TEST_ID = str(uuid5(NAMESPACE_URL, "agentic-ielts/e2e/reading"))  # scripts/seed_e2e.py
SLOW_MS = 500.0
TIMEOUT_S = 30.0
MAX_USERS = 40  # a light smoke test, not a stress test
MAX_ROUNDS = 10  # the API accepts 10 submits per learner per minute
SIGN_UP_TRIES = 10

CATALOG = "GET /tests?module=reading"
START = "POST /attempts"
STATE = "GET /attempts/{id}"
AUTOSAVE = "PUT /attempts/{id}/answers"
SUBMIT = "POST /attempts/{id}/submit"


@dataclass(frozen=True)
class Sample:
    endpoint: str
    ms: float
    error: str | None = None


@dataclass(frozen=True)
class Row:
    endpoint: str
    requests: int
    errors: int
    p50_ms: float | None
    p95_ms: float | None


def local_url(url: str) -> str:
    """Return the URL without a trailing slash, or raise ValueError if it is not this machine."""
    parts = urlsplit(url)
    if parts.scheme != "http" or parts.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("the load test only runs against a local API (http://localhost:PORT)")
    return url.rstrip("/")


def answer_batches(state: dict[str, Any]) -> list[list[dict[str, Any]]]:
    """One batch per passage with an accepted answer for every question. Marks do not matter."""
    batches = []
    for section in state["sections"]:
        batch = []
        for group in section["groups"]:
            keys = [option["key"] for option in group["options"] or []]
            for index, question in enumerate(group["questions"]):
                response = {"choice": keys[index % len(keys)]} if keys else {"text": "sample"}
                batch.append({"question_id": question["id"], "response": response})
        batches.append(batch)
    return batches


class Learner:
    """One signed-in user. Failed requests become samples with an error, never exceptions."""

    def __init__(self, client: httpx.Client, token: str) -> None:
        self.client = client
        self.headers = {"Authorization": f"Bearer {token}"}
        self.samples: list[Sample] = []

    def call(
        self,
        endpoint: str,
        path: str,
        valid: Callable[[Any], bool],
        payload: dict[str, Any] | None = None,
    ) -> Any:
        """Send one timed request. Return its JSON body, or None after recording an error."""
        body: Any = None
        error: str | None = None
        method = endpoint.split()[0]
        started = time.perf_counter()
        try:
            response = self.client.request(method, path, json=payload, headers=self.headers)
        except httpx.HTTPError as exc:
            error = type(exc).__name__
        elapsed_ms = (time.perf_counter() - started) * 1000
        if error is None:
            if response.status_code != 200:
                error = f"HTTP {response.status_code}"
            else:
                try:
                    body = response.json()
                    if not valid(body):
                        error = "unexpected body"
                except (ValueError, KeyError, TypeError):
                    error = "unexpected body"
        self.samples.append(Sample(endpoint, elapsed_ms, error))
        return body if error is None else None

    def play_round(self, test_id: str) -> None:
        self.call(CATALOG, "/tests?module=reading", lambda body: test_id in [t["id"] for t in body])
        attempt = self.call(
            START, "/attempts", lambda body: bool(body["id"]), {"test_id": test_id, "mode": "exam"}
        )
        if attempt is None:
            return
        path = f"/attempts/{attempt['id']}"
        state = self.call(STATE, path, lambda body: bool(body["sections"]))
        if state is None:
            return
        for batch in answer_batches(state):
            wanted = {answer["question_id"] for answer in batch}
            self.call(
                AUTOSAVE,
                f"{path}/answers",
                lambda body, wanted=wanted: {row["question_id"] for row in body} == wanted,  # type: ignore[misc]
                {"answers": batch},
            )
        self.call(SUBMIT, f"{path}/submit", lambda body: body["raw_score"] >= 0)


def sign_up(client: httpx.Client, email: str, sleep: Callable[[float], None]) -> str:
    """Register and log in. These calls are limited per address, so wait when told to."""

    def post(path: str, payload: dict[str, str]) -> Any:
        for _ in range(SIGN_UP_TRIES):
            response = client.post(path, json=payload)
            if response.status_code != 429:
                response.raise_for_status()
                return response.json()
            sleep(float(response.headers.get("Retry-After", "60")))
        raise RuntimeError(f"{path} is still rate limited")

    credentials = {"email": email, "password": uuid4().hex}
    post("/auth/register", {**credentials, "display_name": "Load smoke"})
    return str(post("/auth/login", credentials)["access_token"])


def run_load(
    base_url: str,
    *,
    users: int,
    rounds: int,
    test_id: str,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> list[Sample]:
    """Sign the users up one by one, then run each round with all users at once."""
    run_id = uuid4().hex[:8]
    limits = httpx.Limits(max_connections=users, max_keepalive_connections=users)
    with (
        httpx.Client(
            base_url=f"{base_url}/api/v1",
            timeout=TIMEOUT_S,
            limits=limits,
            transport=transport,
            trust_env=False,  # never send local traffic through a proxy
        ) as client,
        ThreadPoolExecutor(max_workers=users) as pool,
    ):
        learners = [
            Learner(client, sign_up(client, f"load-{run_id}-{number}@example.test", sleep))
            for number in range(users)
        ]
        for _ in range(rounds):
            list(pool.map(lambda learner: learner.play_round(test_id), learners))
    return [sample for learner in learners for sample in learner.samples]


def summarize(samples: Sequence[Sample]) -> list[Row]:
    """One row per endpoint, in call order. Percentiles cover the successful requests."""
    rows = []
    for endpoint in dict.fromkeys(sample.endpoint for sample in samples):
        group = [sample for sample in samples if sample.endpoint == endpoint]
        times = [sample.ms for sample in group if sample.error is None]
        p50 = p95 = times[0] if times else None
        if len(times) > 1:
            cuts = statistics.quantiles(times, n=100, method="inclusive")
            p50, p95 = cuts[49], cuts[94]
        rows.append(Row(endpoint, len(group), len(group) - len(times), p50, p95))
    return rows


def markdown(rows: Sequence[Row]) -> str:
    def ms(value: float | None) -> str:
        return "n/a" if value is None else f"{value:.1f}"

    lines = ["| Endpoint | Requests | Errors | p50 ms | p95 ms |", "|---|---:|---:|---:|---:|"]
    lines += [
        f"| {r.endpoint} | {r.requests} | {r.errors} | {ms(r.p50_ms)} | {ms(r.p95_ms)} |"
        for r in rows
    ]
    slow = [r.endpoint for r in rows if r.p95_ms is not None and r.p95_ms > SLOW_MS]
    return "\n".join([*lines, "", f"Above {SLOW_MS:.0f} ms at p95: {', '.join(slow) or 'none'}"])


def bounded(maximum: int) -> Callable[[str], int]:
    def parse(text: str) -> int:
        value = int(text)
        if not 1 <= value <= maximum:
            raise argparse.ArgumentTypeError(f"must be between 1 and {maximum}")
        return value

    return parse


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Light load smoke test for a local Reading API.")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--users", type=bounded(MAX_USERS), default=20)
    parser.add_argument("--rounds", type=bounded(MAX_ROUNDS), default=3)
    parser.add_argument("--test-id", default=FIXTURE_TEST_ID, help="a published Reading test")
    args = parser.parse_args(argv)
    try:
        base_url = local_url(args.base_url)
    except ValueError as exc:
        parser.error(str(exc))

    samples = run_load(base_url, users=args.users, rounds=args.rounds, test_id=args.test_id)
    rows = summarize(samples)
    print(f"Date: {datetime.now(UTC):%Y-%m-%d %H:%M} UTC")
    print(
        f"Machine: {platform.system()} {platform.machine()}, "
        f"{os.cpu_count()} logical CPUs, Python {platform.python_version()}"
    )
    print(f"Load: {args.users} users, {args.rounds} rounds\n")
    print(markdown(rows))
    errors = sorted({f"{s.endpoint}: {s.error}" for s in samples if s.error})
    if errors:
        print("\nErrors:", *errors, sep="\n- ")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
