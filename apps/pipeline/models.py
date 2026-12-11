"""Structured script-generation models shared by pipeline nodes."""

from pydantic import BaseModel, ConfigDict, Field

from listening_core.schemas.question_bank import QuestionType


class Speaker(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, description="A stable, spoken name for this speaker.")
    accent: str = Field(min_length=1)
    gender: str = Field(min_length=1)
    voice_id: str | None = None


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speaker_id: str = Field(min_length=1)
    text: str = Field(description="Only the words spoken in this turn.")


class PlantedFact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    text: str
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
