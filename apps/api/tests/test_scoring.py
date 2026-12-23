from collections.abc import Callable
from typing import Any, cast
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.deps import Cursor
from app.routers.results import feedback_queue, grader
from app.services.bands import BandResult
from app.services.bands import band_for as band_for_module
from app.services.feedback.worker import default_lang
from app.services.scoring import GradedSlot, ScoredSlot, band_for, summarize
from listening_core.config import (
    DEFAULT_READING_EXAM_SECONDS,
    DEFAULT_READING_GRACE_SECONDS,
    load_llm_settings,
    load_reading_settings,
)
from listening_core.schemas.question_bank import QuestionType

from .conftest import SeededTest, as_user


def test_every_band_boundary() -> None:
    expected = (
        [None] * 11
        + [4] * 2
        + [4.5] * 3
        + [5] * 2
        + [5.5] * 5
        + [6] * 3
        + [6.5] * 4
        + [7] * 2
        + [7.5] * 3
        + [8] * 2
        + [8.5] * 2
        + [9] * 2
    )
    assert [band_for(i, 40)["band"] for i in range(41)] == expected


def test_section_totals_and_partial() -> None:
    kind = QuestionType.MATCHING
    slot = ScoredSlot(uuid4(), 1, kind, True)
    result = summarize([slot, ScoredSlot(uuid4(), 2, kind, False)])
    assert result["band_estimate"] is None
    assert result["section_scores"] == {1: 1, 2: 0}
    assert result["type_counts"] == {kind: (2, 1)}
    with pytest.raises(ValueError, match="duplicate"):
        summarize([slot, slot])


def test_submit_and_read_stored_result(
    client: TestClient,
    db: Cursor,
    make_user: Callable[[], UUID],
    make_test: Callable[..., SeededTest],
) -> None:
    seeded = make_test(sections=1)
    headers = as_user(make_user())
    api = cast(FastAPI, client.app)
    calls = []

    def grade(rows: list[dict[str, Any]]) -> list[GradedSlot]:
        calls.append(len(rows))
        return [
            GradedSlot(
                question_id=r["question_id"],
                is_correct=r["response"] is not None,
                reason_code="correct" if r["response"] else "blank",
            )
            for r in rows
        ]

    queue = Mock()
    api.dependency_overrides[grader] = lambda: grade
    api.dependency_overrides[feedback_queue] = lambda: queue
    attempt = client.post(
        "/api/v1/attempts", headers=headers, json={"test_id": str(seeded.id), "mode": "practice"}
    ).json()["id"]
    path = f"/api/v1/attempts/{attempt}"
    before = client.get(path + "/result", headers=headers)
    assert before.status_code == 409 and before.json()["error"]["code"] == "attempt_not_submitted"
    client.post(path + "/sections/1/start", headers=headers).raise_for_status()
    client.put(
        path + "/answers/" + str(seeded.questions[1][0]),
        headers=headers,
        json={"response": {"text": "fixture"}},
    ).raise_for_status()
    first = client.post(path + "/submit", headers=headers)
    first.raise_for_status()
    assert client.post(path + "/submit", headers=headers).json() == first.json()
    queue.enqueue.assert_called_once_with(UUID(attempt), default_lang())
    assert calls == [3]
    result = client.get(path + "/result", headers=headers).json()
    assert result["raw_score"] == sum(q["is_correct"] for q in result["questions"]) == 1
    assert result["band_estimate"] is None and result["accuracy_percent"] == pytest.approx(100 / 3)
    assert sum(t["attempted"] for t in result["type_accuracy"]) == 3
    assert len(result["questions"]) == 3 and all(q["evidence"] for q in result["questions"])
    db.execute("SELECT raw_score FROM attempts WHERE id=%s", (attempt,))
    assert db.fetchone() == {"raw_score": result["raw_score"]}
    assert client.get(path + "/result", headers=as_user(make_user())).status_code == 403


def test_submit_grades_with_the_real_grader(
    client: TestClient,
    db: Cursor,
    make_user: Callable[[], UUID],
    make_test: Callable[..., SeededTest],
) -> None:
    # No grader override: submit runs listening_core.grading.grade_attempt (L-26).
    seeded = make_test(sections=1)
    headers = as_user(make_user())
    api = cast(FastAPI, client.app)
    api.dependency_overrides[feedback_queue] = lambda: Mock()
    first, second, choice = seeded.questions[1]
    db.execute("SELECT correct_answer FROM questions WHERE id=%s", (first,))
    row = db.fetchone()
    assert row is not None
    key = row["correct_answer"]

    attempt = client.post(
        "/api/v1/attempts", headers=headers, json={"test_id": str(seeded.id), "mode": "practice"}
    ).json()["id"]
    path = f"/api/v1/attempts/{attempt}"
    client.post(path + "/sections/1/start", headers=headers).raise_for_status()
    for question, response in (
        (first, {"text": f"  {key.upper()} "}),
        (second, {"text": "Elsewhere"}),
        (choice, {"choice": "B"}),
    ):
        client.put(
            f"{path}/answers/{question}", headers=headers, json={"response": response}
        ).raise_for_status()

    submitted = client.post(path + "/submit", headers=headers)
    assert submitted.status_code == 200
    assert submitted.json()["raw_score"] == 2
    assert submitted.json()["section_scores"] == [{"section_no": 1, "raw_score": 2}]

    result = client.get(path + "/result", headers=headers)
    assert result.status_code == 200
    grades = {
        q["question_id"]: (q["is_correct"], q["reason_code"]) for q in result.json()["questions"]
    }
    assert grades == {
        str(first): (True, "correct"),
        str(second): (False, "wrong"),
        str(choice): (True, "correct"),
    }
    assert result.json()["raw_score"] == 2


# --------------------------------------------------------------------------- R-03 band tables


_LISTENING_EXPECTED: list[float | None] = (
    [None] * 11
    + [4.0] * 2
    + [4.5] * 3
    + [5.0] * 2
    + [5.5] * 5
    + [6.0] * 3
    + [6.5] * 4
    + [7.0] * 2
    + [7.5] * 3
    + [8.0] * 2
    + [8.5] * 2
    + [9.0] * 2
)

_READING_ACADEMIC_EXPECTED: list[float | None] = (
    [None] * 4
    + [2.5] * 2
    + [3.0] * 2
    + [3.5] * 2
    + [4.0] * 3
    + [4.5] * 2
    + [5.0] * 4
    + [5.5] * 4
    + [6.0] * 4
    + [6.5] * 3
    + [7.0] * 3
    + [7.5] * 2
    + [8.0] * 2
    + [8.5] * 2
    + [9.0] * 2
)

_READING_GENERAL_EXPECTED: list[float | None] = (
    [None] * 9
    + [3.0] * 3
    + [3.5] * 3
    + [4.0] * 4
    + [4.5] * 4
    + [5.0] * 4
    + [5.5] * 3
    + [6.0] * 2
    + [6.5] * 2
    + [7.0] * 2
    + [7.5] * 1
    + [8.0] * 2
    + [8.5] * 1
    + [9.0] * 1
)


@pytest.mark.parametrize(
    ("module", "exam_type", "expected", "below_label"),
    [
        ("listening", None, _LISTENING_EXPECTED, "Below Band 4 (no estimate)"),
        ("reading", "academic", _READING_ACADEMIC_EXPECTED, "Below Band 2.5 (no estimate)"),
        ("reading", "general", _READING_GENERAL_EXPECTED, "Below Band 3 (no estimate)"),
    ],
)
@pytest.mark.parametrize("raw", range(41))
def test_band_for_every_raw_score_all_tables(
    module: str,
    exam_type: str | None,
    expected: list[float | None],
    below_label: str,
    raw: int,
) -> None:
    result = band_for_module(module, exam_type, raw)
    expected_band = expected[raw]
    expected_label = "Estimated" if expected_band is not None else below_label
    assert result == BandResult(band=expected_band, label=expected_label)


@pytest.mark.parametrize(
    ("module", "exam_type", "boundaries"),
    [
        (
            "listening",
            None,
            [
                (0, 10, None),
                (11, 12, 4.0),
                (13, 15, 4.5),
                (16, 17, 5.0),
                (18, 22, 5.5),
                (23, 25, 6.0),
                (26, 29, 6.5),
                (30, 31, 7.0),
                (32, 34, 7.5),
                (35, 36, 8.0),
                (37, 38, 8.5),
                (39, 40, 9.0),
            ],
        ),
        (
            "reading",
            "academic",
            [
                (0, 3, None),
                (4, 5, 2.5),
                (6, 7, 3.0),
                (8, 9, 3.5),
                (10, 12, 4.0),
                (13, 14, 4.5),
                (15, 18, 5.0),
                (19, 22, 5.5),
                (23, 26, 6.0),
                (27, 29, 6.5),
                (30, 32, 7.0),
                (33, 34, 7.5),
                (35, 36, 8.0),
                (37, 38, 8.5),
                (39, 40, 9.0),
            ],
        ),
        (
            "reading",
            "general",
            [
                (0, 8, None),
                (9, 11, 3.0),
                (12, 14, 3.5),
                (15, 18, 4.0),
                (19, 22, 4.5),
                (23, 26, 5.0),
                (27, 29, 5.5),
                (30, 31, 6.0),
                (32, 33, 6.5),
                (34, 35, 7.0),
                (36, 36, 7.5),
                (37, 38, 8.0),
                (39, 39, 8.5),
                (40, 40, 9.0),
            ],
        ),
    ],
)
def test_band_for_row_boundaries(
    module: str,
    exam_type: str | None,
    boundaries: list[tuple[int, int, float | None]],
) -> None:
    for low, high, expected_band in boundaries:
        assert band_for_module(module, exam_type, low).band == expected_band
        assert band_for_module(module, exam_type, high).band == expected_band


@pytest.mark.parametrize(
    ("module", "exam_type", "raw"),
    [
        ("listening", None, -1),
        ("listening", None, 41),
        ("reading", "academic", -1),
        ("reading", "general", 41),
        ("listening", "academic", 20),
        ("reading", None, 20),
        ("reading", "unknown", 20),
        ("writing", None, 20),
    ],
)
def test_band_for_rejects_invalid_inputs(module: str, exam_type: str | None, raw: int) -> None:
    with pytest.raises(ValueError):
        band_for_module(module, exam_type, raw)


def test_reading_and_validator_alt_config_defaults_and_overrides() -> None:
    defaults = load_reading_settings({})
    assert defaults.exam_seconds == DEFAULT_READING_EXAM_SECONDS == 3600
    assert defaults.grace_seconds == DEFAULT_READING_GRACE_SECONDS == 10

    overridden = load_reading_settings(
        {"READING_EXAM_SECONDS": "1800", "READING_GRACE_SECONDS": "30"}
    )
    assert overridden.exam_seconds == 1800
    assert overridden.grace_seconds == 30

    with pytest.raises(ValueError):
        load_reading_settings({"READING_EXAM_SECONDS": "not-an-int"})
    with pytest.raises(ValueError):
        load_reading_settings({"READING_EXAM_SECONDS": "0"})
    with pytest.raises(ValueError):
        load_reading_settings({"READING_GRACE_SECONDS": "-1"})

    assert load_llm_settings({}).model_validator_alt == ""
    assert (
        load_llm_settings({"LLM_MODEL_VALIDATOR_ALT": "openai/gpt-oss-20b"}).model_validator_alt
        == "openai/gpt-oss-20b"
    )
