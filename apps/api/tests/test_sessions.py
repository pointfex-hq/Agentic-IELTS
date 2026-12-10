from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.services.sessions import SessionError, owned_attempt, start_attempt


def test_attempt_owner_required() -> None:
    db = Mock()
    db.fetchone.return_value = {"user_id": uuid4()}
    with pytest.raises(SessionError, match="forbidden"):
        owned_attempt(db, uuid4(), uuid4())


def test_exam_requires_four_sections() -> None:
    db = Mock()
    test_id = uuid4()
    db.fetchall.side_effect = [[{"id": test_id}], [{"section_no": 1}]]
    with pytest.raises(SessionError, match="invalid_sections"):
        start_attempt(db, uuid4(), test_id, "exam", None)
