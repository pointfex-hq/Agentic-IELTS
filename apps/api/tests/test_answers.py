import pytest

from app.services.answers import AnswerError, validate_response
from listening_core.schemas.question_bank import QuestionType, is_text_answer


@pytest.mark.parametrize("kind", list(QuestionType))
def test_payload_matches_question(kind: QuestionType) -> None:
    if is_text_answer(kind):
        assert validate_response(kind, set(), {"text": "   "}) == {"text": ""}
        for value in ("a" * 201, "a\nb"):
            with pytest.raises(AnswerError):
                validate_response(kind, set(), {"text": value})
    else:
        assert validate_response(kind, {"A"}, {"choice": "A"}) == {"choice": "A"}
        with pytest.raises(AnswerError):
            validate_response(kind, {"A"}, {"choice": "B"})
