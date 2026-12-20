"""Structured script-generation models shared by pipeline nodes."""

from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from listening_core.schemas.question_bank import QuestionType

# Hyphens that do not break, curly quotes and narrow spaces, mapped to what a keyboard types.
_TYPABLE = str.maketrans("\u2010\u2011\u2018\u2019\u201c\u201d\u00a0\u202f", "--''\"\"  ")


def typable(text: str) -> str:
    """Use keyboard punctuation. The marker compares apostrophes and hyphens exactly
    (R-GRD-11), so a key with a curly apostrophe would mark "nine o'clock" wrong."""
    return text.translate(_TYPABLE)


TypableText = Annotated[str, AfterValidator(typable)]


class Speaker(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, description="A stable, spoken name for this speaker.")
    accent: str = Field(min_length=1)
    gender: str = Field(min_length=1)
    voice_id: str | None = None


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speaker_id: str = Field(min_length=1)
    text: TypableText = Field(description="Only the words spoken in this turn.")


class PlantedFact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    text: TypableText
    question_type_hint: QuestionType


class Script(BaseModel):
    model_config = ConfigDict(extra="forbid")

    turns: list[Turn]
    speakers: list[Speaker]
    planted_facts: list[PlantedFact] = Field(
        description="Answer-bearing facts that appear verbatim in the spoken turns."
    )


class CheckReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passed: bool
    errors: list[str]
    word_count: int
    expected_word_count: float
    min_word_count: int
    max_word_count: int
    speaker_count: int
