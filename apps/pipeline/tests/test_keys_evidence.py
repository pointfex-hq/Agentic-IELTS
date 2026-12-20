import copy
import re
from collections.abc import Mapping
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType
from typing import Any
from uuid import UUID

import pytest
from pydantic import BaseModel

from listening_core.llm.fake import FakeCall, FakeLLMClient
from listening_core.schemas.question_bank import QuestionGroup, WordLimit
from listening_core.schemas.transcript import Segment, Transcript

_NODES = Path(__file__).resolve().parents[1] / "nodes"


def _load(name: str) -> ModuleType:
    spec = spec_from_file_location(name, _NODES / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ke = _load("extract_keys_evidence")
ve = _load("verify_evidence")
gq = _load("generate_questions")  # L-14: the drafts below are its real DraftGroup objects

AUDIO_ID = UUID("00000000-0000-4000-8000-000000000015")
_TURNS = [
    (0, "Clerk", "Good afternoon, Lakeside Holiday Cottages, how can I help?"),
    (6, "Caller", "Hi, I'd like to reserve a cottage for seven nights in August."),
    (12, "Clerk", "Could I take your surname, please?"),
    (18, "Caller", "It's Okafor, that's O-K-A-F-O-R."),
    (24, "Clerk", "And you'd arrive on the ninth? Sorry, no, the eleventh of August."),
    (30, "Caller", "That's right. We'll need the cottage with the larger garden."),
    (36, "Clerk", "Then it's the Willow cottage, not the Beech one, which is smaller."),
    (90, "Clerk", "Parking is free, and the key is in a box by the door."),
    (150, "Clerk", "The cleaning fee is forty pounds, paid when you arrive."),
]
TRANSCRIPT = Transcript(
    audio_id=AUDIO_ID,
    source="script_aligned",
    segments=[
        Segment(start_s=start, end_s=start + 5.0, speaker=speaker, text=text, words=[])
        for start, speaker, text in _TURNS
    ],
)
Q = [UUID(f"00000000-0000-4000-8000-0000000001{n:02d}") for n in range(1, 8)]


def _form_draft() -> Any:
    return gq.DraftGroup(
        id=UUID("00000000-0000-4000-8000-000000000201"),
        type="form_completion",
        instructions="Complete the form below. Write ONE WORD AND/OR A NUMBER for each answer.",
        word_limit={"max_words": 1, "allow_number": True},
        options=None,
        n_correct=None,
        allow_reuse=False,
        image_key=None,
        template=(
            f"- Surname: {{{{Q:{Q[0]}}}}}\n- Arrival: {{{{Q:{Q[1]}}}}}\n"
            f"- Cottage: {{{{Q:{Q[2]}}}}}\n- Nights: {{{{Q:{Q[3]}}}}}"
        ),
        questions=[
            gq.DraftQuestion(
                id=Q[0],
                number=1,
                type="form_completion",
                prompt={"label": "Surname"},
                correct_answer="Okafor",
            ),
            gq.DraftQuestion(
                id=Q[1],
                number=2,
                type="form_completion",
                prompt={"label": "Arrival"},
                correct_answer="11 August",
            ),
            gq.DraftQuestion(
                id=Q[2],
                number=3,
                type="form_completion",
                prompt={"label": "Cottage"},
                correct_answer="Willow",
            ),
            gq.DraftQuestion(
                id=Q[3],
                number=4,
                type="form_completion",
                prompt={"label": "Nights"},
                correct_answer="7",
            ),
        ],
        prompt_versions={"qgen_completion": 1},
    )


def _mcq_draft() -> Any:
    return gq.DraftGroup(
        id=UUID("00000000-0000-4000-8000-000000000202"),
        type="mcq_single",
        instructions="Choose the correct letter, A, B or C.",
        word_limit=None,
        options=[
            {"key": "A", "text": "It is cheaper."},
            {"key": "B", "text": "It has a bigger garden."},
            {"key": "C", "text": "It is nearer the lake."},
        ],
        n_correct=None,
        allow_reuse=False,
        image_key=None,
        template=None,
        questions=[
            gq.DraftQuestion(
                id=Q[4],
                number=5,
                type="mcq_single",
                prompt={"stem": "Why does the caller want that cottage?"},
                correct_answer="B",
            )
        ],
        prompt_versions={"qgen_mcq": 1},
    )


def _map_draft() -> Any:
    return gq.DraftGroup(
        id=UUID("00000000-0000-4000-8000-000000000203"),
        type="map_labelling",
        instructions="Label the map below. Choose the correct letter, A-D.",
        word_limit=None,
        options=[{"key": k, "text": f"Location {k}"} for k in "ABCD"],
        n_correct=None,
        allow_reuse=False,
        image_key="placeholders/map.png",
        template=None,
        questions=[
            gq.DraftQuestion(
                id=Q[5],
                number=6,
                type="map_labelling",
                prompt={"item": "Key box"},
                correct_answer="A",
            ),
            gq.DraftQuestion(
                id=Q[6],
                number=7,
                type="map_labelling",
                prompt={"item": "Parking"},
                correct_answer="C",
            ),
        ],
        prompt_versions={"qgen_labelling": 1},
    )


def _key(
    number: int, answer: str, quote: str, accepted: list[str] | None = None, **extra: Any
) -> dict[str, Any]:
    return {
        "number": number,
        "correct_answer": answer,
        "accepted_answers": accepted or [],
        "quote": quote,
        "difficulty": extra.get("difficulty", 3),
        "distractor_note": extra.get("distractor_note"),
    }


GOOD_KEYS = {
    1: _key(1, "Okafor", "It's Okafor, that's O-K-A-F-O-R.", ["OKAFOR"]),
    2: _key(
        2,
        "11 August",
        "Sorry, no, the eleventh of August.",
        ["11th August", "August 11", "the 11th of August", "August"],
        difficulty=4,
        distractor_note="The ninth is corrected to the eleventh.",
    ),
    3: _key(3, "Willow", "Then it's the Willow cottage, not the Beech one", ["the Willow"]),
    4: _key(4, "7", "a cottage for seven nights in August", ["seven"]),
    5: _key(5, "b", "We'll need the cottage with the larger garden.", ["B"], difficulty=2),
    6: _key(6, "A", "the key is in a box by the door"),
    7: _key(7, "C", "Parking is free"),
}
HALLUCINATED = "The Willow cottage has its own hot tub and sauna."


def _llm(
    first: Mapping[int, dict[str, Any]], retry: Mapping[int, dict[str, Any]] | None = None
) -> Any:
    """Fake LLM: answer for the question numbers in the prompt; re-asks use ``retry``."""

    def respond(call: FakeCall) -> dict[str, Any]:
        numbers = [int(n) for n in re.findall(r'"number": (\d+)', call.user)]
        reask = "These quotes are not in the transcript" in call.user
        source = retry if reask and retry is not None else first
        return {"questions": [source[n] for n in numbers]}

    return FakeLLMClient({"GroupKeys": respond})


def _keyed(draft: Any, fake: Any) -> Any:
    return ke.extract_group_keys(
        fake, ke.DraftGroupIn.model_validate(draft.model_dump()), TRANSCRIPT, model="key-model"
    )


def _question(keyed: Any, question_id: UUID) -> Any:
    return next(q for q in keyed.group.questions if q.id == question_id)


# ---------------------------------------------------------------- good quotes and variants


def test_good_quotes_get_turn_timestamps_keys_and_variants() -> None:
    fake = _llm(GOOD_KEYS)
    keyed = _keyed(_form_draft(), fake)

    assert isinstance(keyed.group, QuestionGroup)
    arrival = _question(keyed, Q[1])
    assert (arrival.evidence.start_s, arrival.evidence.end_s) == (24.0, 29.0)
    assert arrival.evidence.quote == "Sorry, no, the eleventh of August."
    # "11th" is not counted as a number (Rule Book open question 1), so "11th August"
    # breaks ONE WORD AND/OR A NUMBER and is dropped.
    assert arrival.accepted_answers == ["11 August", "August 11"]
    assert arrival.difficulty == 4
    assert arrival.distractor_note == "The ninth is corrected to the eleventh."
    assert all(q.status == "draft" for q in keyed.group.questions)
    assert keyed.prompt_versions == {"qgen_completion": 1, "keys_evidence": 2}
    assert len(fake.calls) == 1
    assert fake.last_call.temperature == 0.4
    assert fake.last_call.schema_name == "GroupKeys"
    assert fake.last_call.model == "key-model"


def test_variants_that_break_the_limit_or_are_fragments_or_automatic_are_dropped() -> None:
    keyed = _keyed(_form_draft(), _llm(GOOD_KEYS))

    assert _question(keyed, Q[0]).accepted_answers == ["Okafor"]
    assert _question(keyed, Q[2]).accepted_answers == ["Willow"]
    assert _question(keyed, Q[3]).accepted_answers == ["7"]
    notes = {qid: entry["notes"] for qid, entry in keyed.validation.items()}
    assert notes[Q[1]] == [
        "Dropped '11th August': it breaks the word limit (R-GEN-09).",
        "Dropped 'the 11th of August': it breaks the word limit (R-GEN-09).",
        "Dropped 'August': it is only part of the key '11 August'.",
    ]
    assert notes[Q[2]] == ["Dropped 'the Willow': it breaks the word limit (R-GEN-09)."]
    assert "the grader already accepts it" in notes[Q[0]][0]
    assert "R-GRD-21" in notes[Q[3]][0]
    assert all("error" not in entry for entry in keyed.validation.values())


@pytest.mark.parametrize(
    ("text", "variants"),
    [
        ("eight pm", ["8 pm"]),
        ("8 pm", ["eight pm"]),
        ("thirty days", ["30 days"]),
        ("twenty five minutes", ["25 minutes", "twenty-five minutes"]),
        ("5 to 7 days", ["five to seven days"]),
        ("11 August", []),  # nobody writes "eleven August"
        ("£50", []),
        ("150 people", []),
        ("07700 123456", []),
        ("family membership", []),
    ],
)
def test_number_variants(text: str, variants: list[str]) -> None:
    assert ke.number_variants(text) == variants


def test_a_number_inside_an_answer_is_accepted_in_digits_and_words() -> None:
    """The marker converts a number only when it is the whole answer (R-GRD-21)."""
    draft = _form_draft()
    draft.word_limit = WordLimit(max_words=2, allow_number=True)
    draft.questions[3].correct_answer = "seven nights"

    keys = copy.deepcopy(GOOD_KEYS)
    keys[4] |= {"correct_answer": "seven nights", "accepted_answers": []}

    keyed = _keyed(draft, _llm(keys))
    assert _question(keyed, Q[3]).accepted_answers == ["seven nights", "7 nights"]


def test_curly_punctuation_in_keys_becomes_typable() -> None:
    key = ke.QuestionKey(
        number=1,
        correct_answer="nine o\u2019clock",
        accepted_answers=["free Wi\u2011Fi"],
        quote="at nine o\u2019clock",
        difficulty=2,
    )
    assert key.correct_answer == "nine o'clock"
    assert key.accepted_answers == ["free Wi-Fi"]


def test_choice_questions_get_upper_case_keys_and_no_accepted_answers() -> None:
    keyed = _keyed(_mcq_draft(), _llm(GOOD_KEYS))
    question = _question(keyed, Q[4])
    assert question.correct_answer == "B"
    assert question.accepted_answers == []
    assert (question.evidence.start_s, question.evidence.end_s) == (30.0, 35.0)
    assert keyed.validation == {}


# ---------------------------------------------------------------- hallucinated quotes


def test_a_hallucinated_quote_is_re_asked_once_with_the_transcript_window() -> None:
    first = {**GOOD_KEYS, 3: _key(3, "Willow", HALLUCINATED)}
    fake = _llm(first, retry=GOOD_KEYS)

    keyed = _keyed(_form_draft(), fake)

    cottage = _question(keyed, Q[2])
    assert (cottage.evidence.start_s, cottage.evidence.end_s) == (36.0, 41.0)
    assert Q[2] not in keyed.validation or "error" not in keyed.validation[Q[2]]
    assert len(fake.calls) == 2
    reask = fake.calls[1].user
    assert re.findall(r'"number": (\d+)', reask) == ["3"]
    assert f"- Question 3: {HALLUCINATED!r}" in reask
    assert "[00:36] Clerk: Then it's the Willow cottage" in reask
    assert "[01:30]" not in reask and "[02:30]" not in reask


def test_a_quote_still_missing_after_the_re_ask_is_flagged() -> None:
    first = {**GOOD_KEYS, 3: _key(3, "Willow", HALLUCINATED)}
    fake = _llm(first, retry=first)

    keyed = _keyed(_form_draft(), fake)

    cottage = _question(keyed, Q[2])
    assert cottage.status == "draft"
    assert keyed.validation[Q[2]]["error"] == "evidence_not_found"
    assert "even after one re-ask" in keyed.validation[Q[2]]["message"]
    assert (cottage.evidence.start_s, cottage.evidence.end_s) == (0.0, 155.0)
    assert cottage.evidence.quote == HALLUCINATED
    assert len(fake.calls) == 2


def test_a_quote_with_the_prompt_timestamp_and_speaker_is_still_found() -> None:
    labelled = {
        **GOOD_KEYS,
        3: _key(3, "Willow", "[00:36] Clerk: Then it's the Willow cottage, not the Beech one"),
    }
    fake = _llm(labelled)

    keyed = _keyed(_form_draft(), fake)

    cottage = _question(keyed, Q[2])
    assert (cottage.evidence.start_s, cottage.evidence.end_s) == (36.0, 41.0)
    assert cottage.evidence.quote == "Then it's the Willow cottage, not the Beech one"
    assert len(fake.calls) == 1


@pytest.mark.parametrize(
    ("quote", "cleaned"),
    [
        ("[00:18] Caller: It's Okafor.", "It's Okafor."),
        (
            "larger garden. [00:36] Clerk: Then it's the Willow",
            "larger garden. Then it's the Willow",
        ),
        ("Clerk: Could I take your surname?", "Could I take your surname?"),
        ("Ask the Clerk at the desk", "Ask the Clerk at the desk"),
        ("Sorry, no, the eleventh", "Sorry, no, the eleventh"),
    ],
)
def test_clean_quote_removes_only_prompt_markers(quote: str, cleaned: str) -> None:
    assert ke.clean_quote(quote, TRANSCRIPT) == cleaned


# ---------------------------------------------------------------- final keys


def test_a_valid_changed_key_is_used_and_noted() -> None:
    first = {**GOOD_KEYS, 1: _key(1, "Okafor-Brown", "It's Okafor, that's O-K-A-F-O-R.")}
    keyed = _keyed(_form_draft(), _llm(first))
    assert _question(keyed, Q[0]).correct_answer == "Okafor-Brown"
    assert keyed.validation[Q[0]]["notes"] == ["Key changed from 'Okafor' to 'Okafor-Brown'."]


@pytest.mark.parametrize(
    ("draft", "number", "bad_key"),
    [(_form_draft, 1, "Mrs Okafor"), (_form_draft, 1, " "), (_mcq_draft, 5, "D")],
)
def test_an_invalid_final_key_keeps_the_proposed_key(draft: Any, number: int, bad_key: str) -> None:
    first = {**GOOD_KEYS, number: {**GOOD_KEYS[number], "correct_answer": bad_key}}
    keyed = _keyed(draft(), _llm(first))
    question = next(q for q in keyed.group.questions if q.number == number)
    expected = {1: "Okafor", 5: "B"}[number]
    assert question.correct_answer == expected
    assert keyed.validation[question.id]["notes"][0].startswith(
        f"Kept the proposed key {expected!r}"
    )


def test_labelling_keys_that_would_repeat_a_letter_are_reverted() -> None:
    first = {**GOOD_KEYS, 7: _key(7, "A", "Parking is free")}
    keyed = _keyed(_map_draft(), _llm(first))
    assert [q.correct_answer for q in keyed.group.questions] == ["A", "C"]
    assert "needs a different letter" in keyed.validation[Q[6]]["notes"][-1]


def test_missing_or_extra_keys_raise() -> None:
    def wrong_numbers(call: FakeCall) -> dict[str, Any]:
        return {"questions": [GOOD_KEYS[1], GOOD_KEYS[1]]}

    with pytest.raises(ke.KeyExtractionError, match=r"\[1, 2, 3, 4\]"):
        _keyed(_form_draft(), FakeLLMClient({"GroupKeys": wrong_numbers}))


@pytest.mark.parametrize(
    ("variant", "answer", "fragment"),
    [
        ("the", "the Willow", True),
        ("week", "week nine", True),
        ("nine", "week nine", True),
        ("the week nine", "week nine", False),
        ("week 9", "week nine", False),
        ("Willow", "the Willow", False),
    ],
)
def test_is_fragment(variant: str, answer: str, fragment: bool) -> None:
    assert ke.is_fragment(variant, answer) is fragment


# ---------------------------------------------------------------- prompt


def test_prompt_shows_numbers_and_proposed_keys_but_no_ids() -> None:
    draft = ke.DraftGroupIn.model_validate(_form_draft().model_dump())
    prompt = ke.render_keys_prompt(draft, TRANSCRIPT)

    assert "- Surname: [Q1]\\n- Arrival: [Q2]" in prompt.user
    assert '"proposed_answer": "11 August"' in prompt.user
    assert "(None means this is the first attempt):\nNone." in prompt.user
    assert "[00:18] Caller: It's Okafor, that's O-K-A-F-O-R." in prompt.user
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-", prompt.user)
    assert "R-GEN-16" in prompt.system and "${" not in prompt.system + prompt.user
    assert (prompt.name, prompt.version) == ("keys_evidence", 2)


def test_quote_window_keeps_segments_near_the_closest_match() -> None:
    window = ke.quote_window(TRANSCRIPT, [HALLUCINATED])
    assert [s.start_s for s in window.segments] == [12.0, 18.0, 24.0, 30.0, 36.0]
    assert ke.quote_window(TRANSCRIPT, [""]) == TRANSCRIPT


# ---------------------------------------------------------------- pipeline nodes


class _State(BaseModel):
    """The §9 GenerationState fields these nodes use (GenerationState is not defined yet)."""

    transcript: Transcript | None = None
    groups: list[Any] = []


def test_extract_node_keys_every_draft_group() -> None:
    state = _State(transcript=TRANSCRIPT, groups=[_form_draft(), _mcq_draft()])
    fake = _llm(GOOD_KEYS)

    result = ke.extract_keys_evidence(state, llm=fake, model="key-model")

    assert [type(g).__name__ for g in result.groups] == ["KeyedGroup", "KeyedGroup"]
    assert [q.number for g in result.groups for q in g.group.questions] == [1, 2, 3, 4, 5]
    assert len(fake.calls) == 2


def test_extract_node_requires_a_transcript() -> None:
    with pytest.raises(ValueError, match="transcript"):
        ke.extract_keys_evidence(_State(groups=[_form_draft()]), llm=_llm(GOOD_KEYS), model="m")


def test_verify_keeps_found_evidence_and_flags_an_edited_quote() -> None:
    keyed = _keyed(_form_draft(), _llm(GOOD_KEYS))
    edited = keyed.group.model_copy(
        update={
            "questions": [
                q.model_copy(
                    update={"evidence": q.evidence.model_copy(update={"quote": HALLUCINATED})}
                )
                if q.id == Q[2]
                else q
                for q in keyed.group.questions
            ]
        }
    )
    state = _State(transcript=TRANSCRIPT, groups=[keyed.model_copy(update={"group": edited})])

    verified = ve.verify_evidence(state).groups[0]

    assert _question(verified, Q[1]).evidence == _question(keyed, Q[1]).evidence
    assert verified.validation[Q[2]]["error"] == "evidence_not_found"
    assert verified.validation[Q[2]]["notes"] == keyed.validation[Q[2]]["notes"]
    assert (
        _question(verified, Q[2]).evidence.start_s,
        _question(verified, Q[2]).evidence.end_s,
    ) == (0.0, 155.0)


def test_verify_clears_the_flag_once_the_quote_is_fixed() -> None:
    first = {**GOOD_KEYS, 3: _key(3, "Willow", HALLUCINATED)}
    flagged = _keyed(_form_draft(), _llm(first, retry=first))
    fixed_questions = [
        q.model_copy(
            update={
                "evidence": q.evidence.model_copy(
                    update={"quote": "the Willow cottage, not the Beech one"}
                )
            }
        )
        if q.id == Q[2]
        else q
        for q in flagged.group.questions
    ]
    fixed = flagged.model_copy(
        update={"group": flagged.group.model_copy(update={"questions": fixed_questions})}
    )

    verified = ve.verify_group(fixed, TRANSCRIPT)

    assert "error" not in verified.validation.get(Q[2], {})
    assert (
        _question(verified, Q[2]).evidence.start_s,
        _question(verified, Q[2]).evidence.end_s,
    ) == (36.0, 41.0)


def test_verify_node_requires_a_transcript() -> None:
    with pytest.raises(ValueError, match="transcript"):
        ve.verify_evidence(_State())
