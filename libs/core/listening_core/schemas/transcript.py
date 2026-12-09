"""Transcript schema with word-level timestamps (MASTER_CONTEXT §5, §6)."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class Word(BaseModel):
    model_config = ConfigDict(extra="forbid")

    w: str
    start_s: float
    end_s: float


class Segment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_s: float
    end_s: float
    speaker: str
    text: str
    words: list[Word]


class Transcript(BaseModel):
    model_config = ConfigDict(extra="forbid")

    audio_id: UUID
    source: Literal["script_aligned", "asr"]
    segments: list[Segment]
