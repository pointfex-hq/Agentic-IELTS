"""Text normalization and word counting for MASTER_CONTEXT §8."""

from unicodedata import normalize as unicode_normalize


def normalize(value: str) -> str:
    """Normalize an answer without changing internal punctuation."""
    # Casefold can introduce combining sequences, so restore NFKC afterwards.
    folded = unicode_normalize("NFKC", unicode_normalize("NFKC", value).casefold())
    return " ".join(folded.split()).strip(" .,;:!?")


def count_words(value: str) -> int:
    """Count whitespace-separated tokens, including hyphenations and numerals."""
    return len(value.split())
