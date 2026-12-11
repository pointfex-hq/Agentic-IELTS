import json
from collections.abc import Sequence
from importlib.resources import files
from timeit import repeat
from uuid import UUID

import pytest
from hypothesis import given
from hypothesis import strategies as st

from listening_core.grading.normalize import count_words, normalize
from listening_core.grading.numbers import int_to_words, words_to_int
from listening_core.grading.text_match import match_text
from listening_core.schemas.grading import GradeResult, ReasonCode
from listening_core.schemas.question_bank import WordLimit

QUESTION_ID = UUID(int=1)
ONE_WORD = WordLimit(max_words=1)
TWO_WORDS = WordLimit(max_words=2)
ONE_WORD_AND_NUMBER = WordLimit(max_words=1, allow_number=True)


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("  \uff27REENWOOD\uff01 ", "greenwood"),
        ("  Garden\t\n  Gloves ", "garden gloves"),
        (" . ;?! ", ""),
        (" . ! : Straße \t ? . ", "strasse"),
        ("  PART-TIME; ", "part-time"),
        ("St Ann's", "st ann's"),
        ("children\u2019s", "children\u2019s"),
        ("£7.50", "£7.50"),
        ("red, white", "red, white"),
        ("(Gloves)", "(gloves)"),
    ],
)
def test_normalize(answer: str, expected: str) -> None:
    assert normalize(answer) == expected


@pytest.mark.parametrize(
    ("answer", "expected"),
    [("", 0), ("part-time", 1), ("14 March", 2), ("2\t 9:30", 2), ("twenty one", 2)],
)
def test_count_words(answer: str, expected: int) -> None:
    assert count_words(answer) == expected


def test_number_round_trips() -> None:
    for value in range(101):
        words = int_to_words(value)
        assert words_to_int(words) == value
        assert words_to_int(words.replace("-", " ")) == value
    assert int_to_words(0) == "zero"
    assert int_to_words(12) == "twelve"
    assert int_to_words(21) == "twenty-one"
    assert int_to_words(49) == "forty-nine"
    assert int_to_words(100) == "one hundred"
    for value in (-1, 101):
        with pytest.raises(ValueError, match="0 to 100"):
            int_to_words(value)
    for words in ("one hundred and one", "one-hundred", "twenty--one", "seventh", "7"):
        assert words_to_int(words) is None


@pytest.mark.parametrize(
    ("response", "accepted", "limit", "reason"),
    [
        ("", ["greenwood"], ONE_WORD, ReasonCode.BLANK),
        (" . ,!? ", ["greenwood"], ONE_WORD, ReasonCode.BLANK),
        ("Colour", ["colour"], ONE_WORD, ReasonCode.CORRECT),
        (" colour. ", ["colour"], ONE_WORD, ReasonCode.CORRECT),
        ("color", ["colour"], ONE_WORD, ReasonCode.CORRECT),
        ("colour", ["color"], ONE_WORD, ReasonCode.CORRECT),
        ("colours", ["color"], ONE_WORD, ReasonCode.PLURAL_MISMATCH),
        ("colours", ["colour", "colors"], ONE_WORD, ReasonCode.CORRECT),
        ("theatre", ["theater"], ONE_WORD, ReasonCode.CORRECT),
        ("maneuvered", ["manoeuvred"], ONE_WORD, ReasonCode.CORRECT),
        ("manoeuvred", ["maneuvered"], ONE_WORD, ReasonCode.CORRECT),
        ("maneuverd", ["manoeuvred"], ONE_WORD, ReasonCode.SPELLING_NEAR_MISS),
        ("analyzes", ["analyses"], ONE_WORD, ReasonCode.SPELLING_NEAR_MISS),
        ("paralyzes", ["paralyses"], ONE_WORD, ReasonCode.SPELLING_NEAR_MISS),
        ("catalyzes", ["catalyses"], ONE_WORD, ReasonCode.SPELLING_NEAR_MISS),
        ("parking metre", ["parking meter"], TWO_WORDS, ReasonCode.SPELLING_NEAR_MISS),
        ("parking metres", ["parking meters"], TWO_WORDS, ReasonCode.SPELLING_NEAR_MISS),
        ("meters", ["metres", "meters"], ONE_WORD, ReasonCode.CORRECT),
        ("kilometer", ["kilometre"], ONE_WORD, ReasonCode.CORRECT),
        ("garden  CENTRE", ["Garden Center"], TWO_WORDS, ReasonCode.CORRECT),
        ("gray theatre", ["grey theater"], TWO_WORDS, ReasonCode.CORRECT),
        ("gray theatres", ["grey theater"], TWO_WORDS, ReasonCode.PLURAL_MISMATCH),
        ("grey thearer", ["gray theatre"], TWO_WORDS, ReasonCode.SPELLING_NEAR_MISS),
        ("20", ["Twenty"], ONE_WORD, ReasonCode.CORRECT),
        ("seven", ["7"], ONE_WORD, ReasonCode.CORRECT),
        ("\uff10", ["zero"], ONE_WORD, ReasonCode.CORRECT),
        ("twenty-one", ["21"], ONE_WORD, ReasonCode.CORRECT),
        ("twenty one", ["twenty-one"], TWO_WORDS, ReasonCode.CORRECT),
        ("twenty one", ["21"], ONE_WORD, ReasonCode.EXCEEDS_WORD_LIMIT),
        ("one hundred", ["100"], TWO_WORDS, ReasonCode.CORRECT),
        ("100", ["one hundred"], ONE_WORD, ReasonCode.CORRECT),
        ("one hundred and fifty", ["150"], None, ReasonCode.WRONG),
        ("room seven", ["room 7"], TWO_WORDS, ReasonCode.WRONG),
        ("fourteen march", ["14 March"], TWO_WORDS, ReasonCode.WRONG),
        ("march 14", ["14 March", "March 14"], TWO_WORDS, ReasonCode.CORRECT),
        ("14 march", ["14 March"], ONE_WORD_AND_NUMBER, ReasonCode.CORRECT),
        ("14 march", ["14 March"], ONE_WORD, ReasonCode.EXCEEDS_WORD_LIMIT),
        ("some 14 march", ["some 14 March"], ONE_WORD_AND_NUMBER, ReasonCode.EXCEEDS_WORD_LIMIT),
        ("fourteen march", ["fourteen March"], ONE_WORD_AND_NUMBER, ReasonCode.EXCEEDS_WORD_LIMIT),
        ("9:30 opening", ["9:30 opening"], ONE_WORD_AND_NUMBER, ReasonCode.EXCEEDS_WORD_LIMIT),
        ("14th march", ["14th March"], ONE_WORD_AND_NUMBER, ReasonCode.EXCEEDS_WORD_LIMIT),
        ("7.50 pounds", ["7.50 pounds"], ONE_WORD_AND_NUMBER, ReasonCode.EXCEEDS_WORD_LIMIT),
        ("£7.50 pounds", ["£7.50 pounds"], ONE_WORD_AND_NUMBER, ReasonCode.EXCEEDS_WORD_LIMIT),
        ("7.50", ["£7.50", "7.50"], ONE_WORD, ReasonCode.CORRECT),
        ("7.50", ["£7.50"], ONE_WORD, ReasonCode.WRONG),
        ("part-time", ["part-time"], ONE_WORD, ReasonCode.CORRECT),
        ("part time", ["part-time"], ONE_WORD, ReasonCode.EXCEEDS_WORD_LIMIT),
        ("part time", ["part-time"], TWO_WORDS, ReasonCode.SPELLING_NEAR_MISS),
        ("parttime", ["part-time"], ONE_WORD, ReasonCode.SPELLING_NEAR_MISS),
        ("part time", ["part-time", "part time"], TWO_WORDS, ReasonCode.CORRECT),
        ("st ann's", ["St Ann's"], TWO_WORDS, ReasonCode.CORRECT),
        ("St Ann\u2019s", ["St Ann's"], TWO_WORDS, ReasonCode.SPELLING_NEAR_MISS),
        ("childrens", ["children's"], ONE_WORD, ReasonCode.SPELLING_NEAR_MISS),
        ("it's", ["its"], ONE_WORD, ReasonCode.WRONG),
        ("garden glove", ["garden gloves"], ONE_WORD, ReasonCode.EXCEEDS_WORD_LIMIT),
        ("glove", ["gloves"], ONE_WORD, ReasonCode.PLURAL_MISMATCH),
        ("boxes", ["box"], ONE_WORD, ReasonCode.PLURAL_MISMATCH),
        ("boxes of paper", ["box of paper"], None, ReasonCode.PLURAL_MISMATCH),
        ("children", ["child"], ONE_WORD, ReasonCode.WRONG),
        ("coluor", ["color"], ONE_WORD, ReasonCode.SPELLING_NEAR_MISS),
        ("pemberten", ["pemberton"], ONE_WORD, ReasonCode.SPELLING_NEAR_MISS),
        ("accomodaton", ["accommodation"], ONE_WORD, ReasonCode.SPELLING_NEAR_MISS),
        ("glosery", ["glossary"], ONE_WORD, ReasonCode.WRONG),
        ("abcdefgca", ["abcdefgabc"], ONE_WORD, ReasonCode.SPELLING_NEAR_MISS),
        ("garden", ["garden gloves"], TWO_WORDS, ReasonCode.WRONG),
        ("museum", [], ONE_WORD, ReasonCode.WRONG),
    ],
)
def test_match_text(
    response: str, accepted: list[str], limit: WordLimit | None, reason: ReasonCode
) -> None:
    expected_correct = reason == ReasonCode.CORRECT
    assert match_text(response, accepted, limit, question_id=QUESTION_ID) == GradeResult(
        question_id=QUESTION_ID,
        is_correct=expected_correct,
        reason_code=reason,
        matched_answer=normalize(response) if expected_correct else None,
    )


def test_spelling_pairs_are_distinct_and_bidirectional() -> None:
    raw = files("listening_core").joinpath("grading", "uk_us.json").read_text(encoding="utf-8")
    pairs: dict[str, str] = json.loads(raw)
    assert len(pairs) >= 150
    assert len(set(pairs.values())) == len(pairs)
    assert pairs.keys().isdisjoint(pairs.values())
    for uk, us in pairs.items():
        assert match_text(uk, [us], ONE_WORD, question_id=QUESTION_ID).is_correct
        assert match_text(us, [uk], ONE_WORD, question_id=QUESTION_ID).is_correct


@given(st.text())
def test_normalize_is_idempotent(value: str) -> None:
    assert normalize(normalize(value)) == normalize(value)


@given(
    st.sampled_from(
        [
            ("greenwood", "greenwood"),
            ("garden gloves", "garden gloves"),
            ("colour", "color"),
            ("grey theatre", "gray theater"),
            ("twenty-one", "21"),
            ("part-time", "part-time"),
            ("strasse", "Straße"),
        ]
    ),
    st.sampled_from([" ", "\t", "\r\n", "\u00a0", "  "]),
    st.text(alphabet=" .,;:!?", max_size=8),
    st.booleans(),
)
def test_normalize_preserves_correct_grades(
    pair: tuple[str, str], whitespace: str, punctuation: str, uppercase: bool
) -> None:
    response, answer = pair
    if uppercase:
        response = response.upper()
    decorated = f"{punctuation}{whitespace}{whitespace.join(response.split())}{punctuation}"
    original = match_text(decorated, [answer], TWO_WORDS, question_id=QUESTION_ID)
    assert original.is_correct
    normalized = match_text(normalize(decorated), [answer], TWO_WORDS, question_id=QUESTION_ID)
    assert normalized == original


def test_forty_matches_finish_within_twenty_milliseconds() -> None:
    cases: Sequence[tuple[str, list[str]]] = [
        ("  COLOUR.  ", ["color"]),
        ("twenty-one", ["21"]),
        ("grey thearer", ["gray theatre"]),
        ("accomodaton", ["accommodation"]),
        ("standartised", ["standardized", "regularised"]),
        ("childrens", ["children's"]),
        ("garden gloves", ["garden glove"]),
        ("glosery", ["glossary", "dictionary", "vocabulary"]),
    ] * 5

    def grade_batch() -> None:
        for response, answers in cases:
            match_text(response, answers, TWO_WORDS, question_id=QUESTION_ID)

    elapsed = min(repeat(grade_batch, repeat=5, number=1))
    assert elapsed < 0.020, f"40 matches took {elapsed * 1000:.2f} ms"


def test_near_miss_handles_many_spelling_alternatives() -> None:
    accepted = ["grey theatre catalogue " * 5 + "grey"]
    near = "gray theater catalog " * 5 + "gry"
    wrong = "gray theater catalog " * 5 + "banana"
    assert match_text(near, accepted, None, question_id=QUESTION_ID).reason_code == (
        ReasonCode.SPELLING_NEAR_MISS
    )
    assert (
        match_text(wrong, accepted, None, question_id=QUESTION_ID).reason_code == ReasonCode.WRONG
    )
