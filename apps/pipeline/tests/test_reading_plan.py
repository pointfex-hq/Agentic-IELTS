"""Tests for the Reading passage plan and seed blueprint (R-15)."""

import json
import random
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import pytest
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from listening_core.llm.fake import FakeLLMClient
from listening_core.schemas.question_bank import LISTENING_TYPES

if TYPE_CHECKING:
    from reading.plan_passage import (
        FactSheet,
        PassagePlan,
        load_reading_blueprint,
        plan_passage,
        reading_section_blueprint,
    )
else:
    from nodes.reading.plan_passage import (
        FactSheet,
        PassagePlan,
        load_reading_blueprint,
        plan_passage,
        reading_section_blueprint,
    )


class ReadingPlanState(BaseModel):
    model_config = ConfigDict(extra="allow")

    exam_type: Literal["academic", "general"]
    section_no: int = Field(ge=1, le=3)
    topic: str = ""
    blueprint_slice: list[dict[str, object]] = Field(default_factory=list)
    used_topics: list[str] = Field(default_factory=list)
    plan: object | None = None
    fact_sheet: object | None = None


def _fact_sheet(claim_count: int = 14) -> dict[str, object]:
    claims = [
        {
            "id": f"c{i}",
            "text": f"Atomic claim number {i} describes a verified detail.",
            "kind": "detail",
        }
        for i in range(1, claim_count + 1)
    ]
    return {
        "claims": claims,
        "planned_absent": [
            "The project ended in 1905.",
            "Only one community supported it.",
            "Costs always remained unchanged.",
            "The discovery happened at sea.",
        ],
        "forbidden_terms": ["Silver Ridge", "Northmere", "Protocol Z"],
    }


def test_default_reading_blueprint_accepts_every_section() -> None:
    blueprint = load_reading_blueprint()
    totals = {1: 13, 2: 13, 3: 14}
    for exam_type in ("academic", "general"):
        for section_no, expected in totals.items():
            section = reading_section_blueprint(exam_type, section_no)
            groups = section["groups"]
            assert isinstance(groups, list)
            assert sum(int(group["count"]) for group in groups) == expected
            assert isinstance(section["word_target"], dict)
    assert set(blueprint) == {"academic", "general"}


def test_blueprint_rejects_wrong_section_sum(tmp_path: Path) -> None:
    payload = json.loads(
        Path(__file__)
        .resolve()
        .parents[1]
        .joinpath("seed", "reading_blueprint.yaml")
        .read_text(encoding="utf-8")
    )
    payload["academic"]["1"]["groups"][0]["count"] = 6
    path = tmp_path / "reading_blueprint.yaml"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError, match="must sum to 13"):
        load_reading_blueprint(path)


@pytest.mark.parametrize("listening_type", sorted(t.value for t in LISTENING_TYPES))
def test_blueprint_rejects_listening_only_types(tmp_path: Path, listening_type: str) -> None:
    if listening_type not in {
        "form_completion",
        "matching",
        "map_labelling",
        "plan_labelling",
        "diagram_labelling",
    }:
        pytest.skip("Only these are unambiguously Listening-only types")
    payload = json.loads(
        Path(__file__)
        .resolve()
        .parents[1]
        .joinpath("seed", "reading_blueprint.yaml")
        .read_text(encoding="utf-8")
    )
    payload["academic"]["1"]["groups"] = [{"type": listening_type, "count": 13}]
    path = tmp_path / "reading_blueprint.yaml"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError, match=r"Listening-only|unsupported question type"):
        load_reading_blueprint(path)


@pytest.mark.parametrize(
    ("exam_type", "section_no"),
    [
        ("academic", 1),
        ("academic", 2),
        ("academic", 3),
        ("general", 1),
        ("general", 2),
        ("general", 3),
    ],
)
def test_plan_passage_returns_valid_plan_for_all_sections(
    exam_type: Literal["academic", "general"], section_no: int
) -> None:
    fake = FakeLLMClient({"FactSheet": _fact_sheet()})
    state = ReadingPlanState(exam_type=exam_type, section_no=section_no)

    planned = plan_passage(state, llm=fake, model="test-model")

    assert planned.topic
    assert planned.plan is not None
    assert planned.fact_sheet is not None
    assert len(planned.used_topics) == 1
    if isinstance(planned.plan, dict):
        plan = PassagePlan.model_validate(planned.plan)
    else:
        assert isinstance(planned.plan, PassagePlan)
        plan = planned.plan
    assert plan.exam_type == exam_type
    assert plan.section_no == section_no
    assert isinstance(plan.fact_sheet, FactSheet)
    assert plan.blueprint_slice
    assert plan.word_target["min"] < plan.word_target["max"]


def test_plan_passage_chooses_topics_not_used_earlier_in_batch() -> None:
    fake = FakeLLMClient({"FactSheet": _fact_sheet()})
    first = plan_passage(
        ReadingPlanState(exam_type="academic", section_no=1),
        llm=fake,
        model="test-model",
        rng=random.Random(7),
    )
    second = plan_passage(
        first,
        llm=fake,
        model="test-model",
        rng=random.Random(7),
    )
    assert first.topic != second.topic
    assert set(second.used_topics) == {first.topic, second.topic}


def test_too_few_fact_sheet_claims_is_rejected() -> None:
    payload = _fact_sheet(claim_count=13)
    with pytest.raises(ValidationError, match="14-20 atomic claims"):
        FactSheet.model_validate(payload)


def test_claim_fact_sheet_model_rejects_bad_kind() -> None:
    payload = _fact_sheet()
    claims = payload["claims"]
    assert isinstance(claims, list)
    claims[0] = {
        "id": "c1",
        "text": "A claim.",
        "kind": "unsupported",
    }
    with pytest.raises(ValidationError):
        FactSheet.model_validate(payload)
