from uuid import uuid4

import pytest

from app.services.scoring import ScoredSlot, band_for, summarize
from listening_core.schemas.question_bank import QuestionType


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


def test_submitted_attempt_returns_without_regrading() -> None:
    from unittest.mock import Mock

    from app.services.scoring import submit_locked

    user = uuid4()
    db = Mock()
    db.fetchone.return_value = {"status": "submitted", "raw_score": 35, "user_id": user}
    grader = Mock()
    result, created = submit_locked(db, user, uuid4(), grader)
    assert result["raw_score"] == 35 and not created
    grader.assert_not_called()
