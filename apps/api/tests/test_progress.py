from unittest.mock import Mock
from uuid import uuid4

from app.services.progress import progress_summary, update_progress


def test_duplicate_claim_skips_all_writes() -> None:
    db = Mock()
    db.fetchone.return_value = None
    assert not update_progress(db, uuid4())
    assert db.execute.call_count == 1


def test_empty_history_returns_empty_collections() -> None:
    db = Mock()
    db.fetchall.return_value = []
    assert all(series == [] for series in progress_summary(db, uuid4()).values())
