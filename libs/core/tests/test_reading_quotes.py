"""Reading quotes use original paragraph offsets, even after normalisation."""

import pytest

from listening_core.reading.quotes import find_quote, normalize_for_match


@pytest.mark.parametrize(
    ("text", "quote", "original"),
    [
        ("The guide\u2019s map", "GUIDE'S", "guide\u2019s"),
        ("Try a half-day walk", "half\u2011day", "half-day"),
        ("At daybreak\u2014today.", "daybreak\u2013today", "daybreak\u2014today"),
        ("  He said \u201cyes\u201d now", 'said "yes"', "said \u201cyes\u201d"),
        ('He said "yes" now', "\u201cYes\u201d now", '"yes" now'),
        ("  First\tline.\n  Second line.", " LINE. second ", "line.\n  Second"),
        ("One two ONE TWO", "one two", "One two"),
        ("Straße  \uff21\uff22\uff23 \ufb02ower", "abc flower", "\uff21\uff22\uff23 \ufb02ower"),
        ("The Straße after", "STRASSE", "Straße"),
        ("x e\u0301  cafe\u0301  y", "É café", "e\u0301  cafe\u0301"),
        ("a\u00a0  \tb  c", "b", "b"),
        ("We knew it.", "new", "new"),
    ],
)
def test_quote_offsets(text: str, quote: str, original: str) -> None:
    start = text.index(original)
    assert find_quote(text, quote) == (start, start + len(original))


@pytest.mark.parametrize("quote", ["", "  \n ", "lost", "cat sat", "the cot", "cat."])
def test_quote_requires_an_exact_nonempty_substring(quote: str) -> None:
    assert find_quote("The cat, sat", quote) is None


def test_normalize_for_match_keeps_punctuation() -> None:
    assert normalize_for_match("  \uff29t\u2019s \t cold\u2014Straße! \n") == "it's cold-strasse!"
