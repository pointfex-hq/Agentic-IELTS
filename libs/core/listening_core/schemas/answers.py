"""Answer payloads sent by the learner (MASTER_CONTEXT §6)."""

from pydantic import BaseModel, ConfigDict, Field

TEXT_ANSWER_MAX_CHARS = 200


class TextAnswer(BaseModel):
    """Answer to a text-answer question, e.g. ``{"text": "Greenwood"}``."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(max_length=TEXT_ANSWER_MAX_CHARS)


class ChoiceAnswer(BaseModel):
    """Answer to a choice-answer question: one option key, e.g. ``{"choice": "C"}``.

    For ``mcq_multi`` the UI sends one ChoiceAnswer per question slot in the group.
    """

    model_config = ConfigDict(extra="forbid")

    choice: str
