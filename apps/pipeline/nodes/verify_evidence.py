"""Evidence verification: pipeline node 9 (MASTER_CONTEXT §9). Pure code, no LLM.

Every question's evidence quote must be found in the section transcript (normalized fuzzy
match >= 90, ``find_quote`` from L-11). A found quote gets fresh timestamps and loses an
old ``evidence_not_found`` flag. A quote that is not found gets the flag, and its evidence
covers the whole audio so that nobody mistakes it for a located span. Key extraction
(node 8) has already re-asked the LLM once, so this node only flags. Run it again after a
person edits a quote.
"""

from collections.abc import Mapping, Sequence
from typing import Any, Protocol, Self
from uuid import UUID

from listening_core.schemas.question_bank import Evidence, QuestionGroup
from listening_core.schemas.transcript import Transcript
from listening_core.transcripts import DEFAULT_QUOTE_THRESHOLD, find_quote

EVIDENCE_NOT_FOUND = "evidence_not_found"


class KeyedGroupLike(Protocol):
    """``KeyedGroup`` from extract_keys_evidence.py. Pipeline nodes cannot import each
    other (mypy sees apps/pipeline/nodes as top-level modules), so this is structural."""

    @property
    def group(self) -> QuestionGroup: ...

    @property
    def validation(self) -> Mapping[UUID, Mapping[str, Any]]: ...

    def model_copy(
        self, *, update: Mapping[str, Any] | None = None, deep: bool = False
    ) -> Self: ...


def locate_evidence(
    transcript: Transcript, quote: str, threshold: float = DEFAULT_QUOTE_THRESHOLD
) -> Evidence | None:
    """Return evidence timed by ``find_quote``, or None when the quote is not found."""
    match = find_quote(transcript, quote, threshold)
    if match is None or not match[0] < match[1]:
        return None
    return Evidence(start_s=match[0], end_s=match[1], quote=quote.strip())


def whole_audio_evidence(transcript: Transcript, quote: str) -> Evidence:
    """Evidence for a quote that was not found: the whole audio, never a guessed span."""
    if not transcript.segments:
        raise ValueError("the transcript has no segments")
    start_s = min(segment.start_s for segment in transcript.segments)
    end_s = max(segment.end_s for segment in transcript.segments)
    if not start_s < end_s:
        raise ValueError("the transcript has no duration")
    return Evidence(start_s=start_s, end_s=end_s, quote=quote.strip())


def verify_group[KeyedT: KeyedGroupLike](keyed: KeyedT, transcript: Transcript) -> KeyedT:
    """Re-locate every quote of one group and set or clear ``evidence_not_found``."""
    validation = {question_id: dict(entry) for question_id, entry in keyed.validation.items()}
    questions = []
    for question in keyed.group.questions:
        quote = question.evidence.quote
        entry = validation.pop(question.id, {})
        evidence = locate_evidence(transcript, quote)
        if evidence is None:
            evidence = whole_audio_evidence(transcript, quote)
            entry["error"] = EVIDENCE_NOT_FOUND
            entry["message"] = f"The quote is not in the transcript: {quote!r}."
        elif entry.get("error") == EVIDENCE_NOT_FOUND:
            del entry["error"]
            entry.pop("message", None)
        if entry:
            validation[question.id] = entry
        questions.append(question.model_copy(update={"evidence": evidence}))
    group = keyed.group.model_copy(update={"questions": questions})
    return keyed.model_copy(update={"group": group, "validation": validation})


class EvidenceState(Protocol):
    """The ``GenerationState`` fields (§9) this node reads and writes."""

    @property
    def transcript(self) -> Transcript | None: ...

    @property
    def groups(self) -> Sequence[KeyedGroupLike]: ...

    def model_copy(
        self, *, update: Mapping[str, Any] | None = None, deep: bool = False
    ) -> Self: ...


def verify_evidence[StateT: EvidenceState](state: StateT) -> StateT:
    """Re-check the evidence of every group in ``state.groups``."""
    if state.transcript is None:
        raise ValueError("verify_evidence needs state.transcript")
    transcript = state.transcript
    return state.model_copy(update={"groups": [verify_group(g, transcript) for g in state.groups]})
