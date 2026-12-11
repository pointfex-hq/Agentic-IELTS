"""English names for the standalone whole numbers accepted by §8."""

from .normalize import normalize

_UNDER_TWENTY = (
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
)
_TENS = ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")


def int_to_words(value: int) -> str:
    """Return the canonical English spelling of a number from 0 to 100."""
    if not 0 <= value <= 100:
        raise ValueError("expected an integer from 0 to 100")
    if value < 20:
        return _UNDER_TWENTY[value]
    if value == 100:
        return "one hundred"
    tens, ones = divmod(value, 10)
    word = _TENS[tens - 2]
    return f"{word}-{_UNDER_TWENTY[ones]}" if ones else word


_NUMBER_WORDS = tuple(int_to_words(value) for value in range(101))
_WORD_NUMBERS = {words: value for value, words in enumerate(_NUMBER_WORDS)}
_WORD_NUMBERS.update({words.replace("-", " "): value for value, words in enumerate(_NUMBER_WORDS)})
_DIGIT_NUMBERS = {str(value): value for value in range(101)}


def words_to_int(value: str) -> int | None:
    """Parse a whole number written in English with a hyphen or a space."""
    return _WORD_NUMBERS.get(normalize(value))


def number_forms(answer: str) -> tuple[str, ...]:
    """Return accepted equivalents for an entire normalized numeric answer."""
    value = _DIGIT_NUMBERS.get(answer)
    if value is None:
        value = _WORD_NUMBERS.get(answer)
    if value is None:
        return (answer,)
    words = _NUMBER_WORDS[value]
    return tuple(dict.fromkeys((answer, str(value), words, words.replace("-", " "))))
