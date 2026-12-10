from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.services.modes import (
    AttemptWindow,
    ModeError,
    SectionWindow,
    can_issue_audio,
    check_start,
    is_editable,
    review_deadline,
    section_deadline,
)


def test_exam_window_and_replay() -> None:
    start = datetime.now(UTC)
    deadline = section_deadline(start, 60)
    assert deadline - start == timedelta(seconds=90)
    end = review_deadline(deadline, 120)
    attempt = AttemptWindow("exam", False, 1, (1, 2, 3, 4), end)
    section = SectionWindow(1, start, deadline, 0)
    can_issue_audio(attempt, section, start)
    with pytest.raises(ModeError, match="audio_already_played"):
        can_issue_audio(attempt, replace(section, audio_play_count=1), start)
    with pytest.raises(ModeError, match="section_not_started"):
        check_start(attempt, 3, {1})
    assert is_editable(attempt, 1, end - timedelta(microseconds=1))
    assert not is_editable(attempt, 1, end)
    can_issue_audio(replace(attempt, mode="practice"), replace(section, audio_play_count=2), end)
