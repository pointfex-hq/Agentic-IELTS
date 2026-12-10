from uuid import uuid4

import pytest

from app.errors import ApiError, ErrorCode
from app.services.feedback.ratelimit import FeedbackLimiter


def test_regeneration_limit_is_per_learner() -> None:
    users = uuid4(), uuid4()
    limiter = FeedbackLimiter(1)
    for user in users:
        limiter.check(user)
    with pytest.raises(ApiError) as error:
        limiter.check(users[0])
    assert (error.value.status, error.value.code) == (429, ErrorCode.RATE_LIMITED)
