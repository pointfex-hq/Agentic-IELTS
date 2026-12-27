"""LLM explanation output and error tags (MASTER_CONTEXT §6, §11)."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class ErrorTag(StrEnum):
    SPELLING = "spelling"
    PLURAL = "plural"
    WORD_LIMIT = "word_limit"
    NUMBER_CONFUSION = "number_confusion"
    BLANK = "blank"
    DISTRACTOR_TRAP = "distractor_trap"
    PARAPHRASE_MISS = "paraphrase_miss"
    MISSED_SIGNPOST = "missed_signpost"
    TFNG_CONFUSION = "tfng_confusion"  # Reading, set by a rule (§R10)
    MAIN_IDEA_MISS = "main_idea_miss"  # Reading, set by the LLM (§R10)
    OTHER = "other"


class Explanation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    why_wrong: str
    where_in_audio: str
    tip: str
    error_tag: ErrorTag
