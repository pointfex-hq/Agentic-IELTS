"""Exact, normalised Reading quote lookup with original character offsets (§R8)."""

from bisect import bisect_right
from unicodedata import normalize

_PUNCTUATION = str.maketrans(
    {
        **dict.fromkeys("\u2018\u2019\u201b\u02bc", "'"),
        **dict.fromkeys("\u201c\u201d\u201e\u201f", '"'),
        **dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212", "-"),
    }
)


def normalize_for_match(text: str) -> str:
    folded = normalize("NFKC", text).casefold().translate(_PUNCTUATION)
    return " ".join(folded.split())


def find_quote(paragraph_text: str, quote: str) -> tuple[int, int] | None:
    """Return the first match as a half-open slice of the original paragraph."""
    needle = normalize_for_match(quote)
    if not needle:
        return None
    start = normalize_for_match(paragraph_text).find(needle)
    if start < 0:
        return None

    # A source character can expand (ß -> ss), while combining marks and spaces
    # can disappear. Locate each boundary by the length of the normalised prefix.
    def prefix_length(stop: int) -> int:
        return len(normalize_for_match(paragraph_text[:stop]))

    boundaries = range(len(paragraph_text) + 1)
    left = bisect_right(boundaries, start, key=prefix_length) - 1
    end = start + len(needle)
    right = bisect_right(boundaries, end, key=prefix_length) - 1
    if prefix_length(right) < end:
        right += 1  # The match ends inside an expanded character.
    # Trailing whitespace does not contribute to the length of a prefix.
    return left, len(paragraph_text[:right].rstrip())
