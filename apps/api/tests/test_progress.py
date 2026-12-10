from collections.abc import Callable
from typing import Any
from uuid import UUID

from fastapi.testclient import TestClient

from app.deps import Cursor
from app.services.progress import update_progress

from .conftest import SeededTest, as_user


def test_progress_after_tagging(
    db: Cursor,
    client: TestClient,
    make_user: Callable[[], UUID],
    make_test: Callable[..., SeededTest],
) -> None:
    user = make_user()
    seeded = make_test()
    path = "/api/v1/me/progress"

    def summary() -> dict[str, Any]:
        response = client.get(path, headers=as_user(user))
        assert response.status_code == 200
        return dict(response.json())

    assert client.get(path).status_code == 401
    assert summary()["history"] == []
    for i in range(2):
        db.execute(
            """INSERT INTO attempts(user_id,test_id,mode,section_nos,status,started_at,
          submitted_at,raw_score) VALUES (%s,%s,'practice','{1,2,3,4}','submitted',now(),now(),0)
          RETURNING id""",
            (user, seeded.id),
        )
        row = db.fetchone()
        assert row
        attempt = row["id"]
        for q in [q for ids in seeded.questions.values() for q in ids]:
            db.execute(
                """INSERT INTO answers(attempt_id,question_id,response,saved_at,is_correct)
                VALUES (%s,%s,'{}',now(),false)""",
                (attempt, q),
            )
        assert not update_progress(db, attempt)
        db.execute(
            "UPDATE answers SET error_tags=ARRAY['spelling'] WHERE attempt_id=%s", (attempt,)
        )
        assert update_progress(db, attempt)
        assert not update_progress(db, attempt)
        result = summary()
        assert result["weakest_types"] == (["form_completion"] if i else [])
        assert result["recent_type_accuracy"] == result["type_accuracy"]
        assert result["error_tags"] == {"spelling": 12 * (i + 1)}
        assert len(result["history"]) == i + 1
