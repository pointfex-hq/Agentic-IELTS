import copy
import json
import re
from collections.abc import Callable
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from pydantic import BaseModel, ValidationError

from listening_core.llm.fake import FakeCall, FakeLLMClient
from listening_core.schemas.question_bank import (
    LABELLING_TYPES,
    LISTENING_TYPES,
    TEMPLATE_PLACEHOLDER,
    QuestionGroup,
    QuestionType,
    is_text_answer,
)
from listening_core.schemas.transcript import Segment, Transcript

_NODE_PATH = Path(__file__).resolve().parents[1] / "nodes" / "generate_questions.py"
_spec = spec_from_file_location("generate_questions", _NODE_PATH)
assert _spec is not None and _spec.loader is not None
gq = module_from_spec(_spec)
_spec.loader.exec_module(gq)

FIXTURES = Path(__file__).resolve().parents[3] / "libs" / "core" / "tests" / "fixtures"
RULES = gq.load_generation_rules()
AUDIO_ID = UUID("00000000-0000-4000-8000-000000000014")


def _transcript(section_no: int, turns: list[tuple[str, str]]) -> tuple[int, Transcript]:
    segments = [
        Segment(start_s=6.0 * i, end_s=6.0 * i + 5.0, speaker=speaker, text=text, words=[])
        for i, (speaker, text) in enumerate(turns)
    ]
    return section_no, Transcript(audio_id=AUDIO_ID, source="script_aligned", segments=segments)


SAMPLE_TRANSCRIPTS = [
    _transcript(
        1,
        [
            ("Clerk", "Good afternoon, Lakeside Holiday Cottages, how can I help?"),
            ("Caller", "Hi, I'd like to reserve a cottage for a week in August."),
            ("Clerk", "Lovely. Could I take your surname, please?"),
            ("Caller", "It's Okafor, that's O-K-A-F-O-R."),
            ("Clerk", "And you'd arrive on the ninth? Sorry, no, the eleventh."),
        ],
    ),
    _transcript(
        2,
        [
            ("Guide", "Welcome to the Old Mill Museum. Audio guides are free at the desk."),
            ("Guide", "Straight ahead is the weaving room; volunteers run the looms on Saturdays."),
            ("Guide", "You can take photos anywhere except the archive, with its fragile letters."),
            ("Guide", "The top-floor café shuts at four, half an hour before the shop."),
        ],
    ),
    _transcript(
        3,
        [
            ("Maya", "Should we survey students or interview staff for the transport project?"),
            ("Tom", "A survey reaches more people, but interviews give us richer detail."),
            ("Priya", "I'd combine both, although that doubles our workload."),
            ("Maya", "Fine, survey first, then interview three lecturers afterwards."),
        ],
    ),
    _transcript(
        4,
        [
            ("Lecturer", "Today we turn to the history of paper making in East Asia."),
            ("Lecturer", "Early paper used tree bark, old rope and worn fishing nets."),
            ("Lecturer", "The second factor in its spread was the growth of trade routes."),
            ("Lecturer", "To sum up, cheap paper changed how ordinary people kept records."),
        ],
    ),
    _transcript(
        1,
        [
            ("Receptionist", "Thanks for calling Northgate Leisure Centre."),
            ("Caller", "Hello, I'm interested in the family membership."),
            ("Receptionist", "It's forty-two pounds a month, or thirty-eight if you pay yearly."),
            ("Caller", "Could we start next Monday?"),
            ("Receptionist", "Of course. Just bring a photo and proof of address."),
        ],
    ),
]


def _canned_group(question_type: QuestionType) -> dict[str, Any]:
    """A contract fixture turned into what the writer returns: no ids, numbers or evidence."""
    group = json.loads((FIXTURES / f"valid_{question_type.value}.json").read_text("utf-8"))
    position = {question["id"]: k for k, question in enumerate(group["questions"], start=1)}
    template = group.get("template")
    if template:
        template = TEMPLATE_PLACEHOLDER.sub(lambda m: f"{{{{Q:{position[m.group(1)]}}}}}", template)
    return {
        "type": group["type"],
        "instructions": group["instructions"],
        "word_limit": group.get("word_limit"),
        "options": group.get("options"),
        "n_correct": group.get("n_correct"),
        "allow_reuse": group.get("allow_reuse", False),
        "template": template,
        "questions": [
            {"prompt": q["prompt"], "correct_answer": q["correct_answer"]}
            for q in group["questions"]
        ],
    }


def _prompt_file(question_type: QuestionType) -> tuple[str, int]:
    """The name and version in a prompt's file name, which its front matter must match."""
    name, version, _ = gq._PROMPT_FILES[question_type].split(".")
    return name, int(version.removeprefix("v"))


def _count(question_type: QuestionType) -> int:
    return len(_canned_group(question_type)["questions"])


def _requested(call: FakeCall) -> tuple[QuestionType, int]:
    question_type = re.search(r"(?m)^Question type: (\w+)$", call.user)
    groups = re.search(r"(?m)^What to return: (\d+) group", call.user)
    assert question_type is not None and groups is not None
    return QuestionType(question_type.group(1)), int(groups.group(1))


def _writer(call: FakeCall) -> dict[str, Any]:
    """Fake LLM: return as many fixture groups of the requested type as the prompt asks for."""
    question_type, groups = _requested(call)
    return {"groups": [_canned_group(question_type) for _ in range(groups)]}


def _with_evidence(draft: Any) -> QuestionGroup:
    """Add what L-15 adds, to prove the draft is a valid §6 group apart from that."""
    data = draft.model_dump(exclude={"prompt_versions"})
    for question in data["questions"]:
        text_type = is_text_answer(question["type"])
        question["accepted_answers"] = [question["correct_answer"]] if text_type else []
        question["evidence"] = {"start_s": 1.0, "end_s": 2.0, "quote": "(set by L-15)"}
    return QuestionGroup.model_validate(data)


# ---------------------------------------------------------------- every type, five transcripts


@pytest.mark.parametrize(
    "sample",
    SAMPLE_TRANSCRIPTS,
    ids=["s1-cottage", "s2-museum", "s3-project", "s4-paper", "s1-gym"],
)
@pytest.mark.parametrize("question_type", sorted(LISTENING_TYPES))
def test_every_type_produces_schema_valid_questions(
    question_type: QuestionType, sample: tuple[int, Transcript]
) -> None:
    section_no, transcript = sample
    fake = FakeLLMClient(default=_writer)

    groups = gq.generate_section_questions(
        fake,
        section_no=section_no,
        transcript=transcript,
        blueprint_slice=[{"type": question_type.value, "count": _count(question_type)}],
        model="test-model",
        rules=RULES,
    )

    first = (section_no - 1) * 10 + 1
    numbers = [q.number for group in groups for q in group.questions]
    assert numbers == list(range(first, first + _count(question_type)))
    source = " ".join(segment.text for segment in transcript.segments)
    for group in groups:
        complete = _with_evidence(group)
        assert complete.type == question_type
        assert (group.image_key is not None) == (question_type in LABELLING_TYPES)
        if group.template:
            refs = {UUID(ref) for ref in TEMPLATE_PLACEHOLDER.findall(group.template)}
            assert refs == {q.id for q in group.questions}
        texts = [v for q in group.questions for v in q.prompt.values()]
        texts += [option.text for option in group.options or []]
        assert all(gq.copied_ngrams(text, source) == [] for text in texts)
        assert group.prompt_versions == dict([_prompt_file(question_type)])
    assert len(fake.calls) == 1
    assert fake.last_call.schema_name == "GeneratedGroups"
    assert fake.last_call.temperature == 0.4
    assert fake.last_call.model == "test-model"


def test_a_section_is_numbered_in_blueprint_order_across_groups() -> None:
    section_no, transcript = SAMPLE_TRANSCRIPTS[1]
    fake = FakeLLMClient(default=_writer)
    blueprint = [
        {"type": "matching", "count": 3},
        {"type": "mcq_single", "count": 2},
        {"type": "map_labelling", "count": 3},
    ]

    groups = gq.generate_section_questions(
        fake, section_no=section_no, transcript=transcript, blueprint_slice=blueprint, model="m"
    )

    assert [group.type for group in groups] == [
        "matching",
        "mcq_single",
        "mcq_single",
        "map_labelling",
    ]
    assert [q.number for g in groups for q in g.questions] == list(range(11, 19))
    assert len(fake.calls) == 3
    assert "Q11 (matching): The map room -> C (" in fake.calls[1].user
    assert "Q14 (mcq_single)" in fake.calls[2].user
    assert "None." in fake.calls[0].user.split("Questions already written for this section:")[1]


# ---------------------------------------------------------------- prompts


@pytest.mark.parametrize("question_type", sorted(LISTENING_TYPES))
def test_prompt_injects_the_rule_book_rules_for_its_type(question_type: QuestionType) -> None:
    section_no, transcript = SAMPLE_TRANSCRIPTS[0]
    prompt = gq.render_question_prompt(
        request=gq.GroupRequest(type=question_type, count=2),
        section_no=section_no,
        transcript=transcript,
        first_number=3,
        previous=[],
        validator_feedback="",
        rules=RULES,
    )

    type_rules = [rule for rule in RULES if rule.question_type == question_type]
    assert len(type_rules) == 7
    for rule in type_rules:
        assert f"- {rule.rule_id} {rule.text}" in prompt.system
    for rule_id in ("R-GEN-01", "R-GEN-03", "R-GEN-04", "R-GEN-11", "R-GEN-14"):
        assert f"- {rule_id} " in prompt.system
    for rule_id in ("R-GEN-10", "R-GEN-12", "R-GEN-16", "R-GEN-30"):
        assert f"- {rule_id} " not in prompt.system
    other_types = {r.rule_id for r in RULES if r.question_type not in (None, question_type)}
    assert not any(f"- {rule_id} " in prompt.system for rule_id in other_types)
    assert "${" not in prompt.system + prompt.user
    assert "name: qgen_" not in prompt.system
    assert (prompt.name, prompt.version) == _prompt_file(question_type)
    assert f"Question type: {question_type.value}" in prompt.user
    assert "numbered 3-4" in prompt.user
    assert "[00:18] Caller: It's Okafor, that's O-K-A-F-O-R." in prompt.user
    assert "(None means this is the first attempt):\nNone." in prompt.user


def test_validator_feedback_from_a_retry_is_in_the_rendered_prompt() -> None:
    section_no, transcript = SAMPLE_TRANSCRIPTS[0]
    fake = FakeLLMClient(default=_writer)
    feedback = ["Q2 solver_mismatch: the solver chose the ninth, not the eleventh."]
    state = _State(section_no=section_no, transcript=transcript, validation=feedback)

    result = generate_questions(state, llm=fake, model="m", rules=RULES)

    assert "- Q2 solver_mismatch: the solver chose the ninth" in fake.last_call.user
    assert result.groups and result.section_no == 1


# ---------------------------------------------------------------- checks and retry


def _copying_writer(call: FakeCall) -> dict[str, Any]:
    response = _writer(call)
    response["groups"][0]["questions"][0]["prompt"] = {
        "label": "The caller would like to reserve a cottage for a week in August, from the"
    }
    return response


def test_failed_checks_are_retried_once_with_the_errors_as_feedback() -> None:
    section_no, transcript = SAMPLE_TRANSCRIPTS[0]
    responses = iter([_copying_writer, _writer])
    fake = FakeLLMClient(default=lambda call: next(responses)(call))

    groups = gq.generate_section_questions(
        fake,
        section_no=section_no,
        transcript=transcript,
        blueprint_slice=[{"type": "sentence_completion", "count": 2}],
        model="m",
        rules=RULES,
    )

    assert len(fake.calls) == 2
    assert "None." in fake.calls[0].user.split("first attempt):")[1]
    retry = fake.calls[1].user
    assert "Your last answer broke these checks:" in retry
    assert "R-GEN-03" in retry and "a cottage for a week in august" in retry
    assert groups[0].questions[0].prompt["label"].startswith("Students must submit")


def test_raises_when_the_retry_still_breaks_the_checks() -> None:
    section_no, transcript = SAMPLE_TRANSCRIPTS[0]

    def too_long(call: FakeCall) -> dict[str, Any]:
        response = _writer(call)
        response["groups"][0]["questions"][0]["correct_answer"] = "the end of week nine"
        return response

    fake = FakeLLMClient(default=too_long)
    with pytest.raises(gq.QuestionGenerationError, match="R-GEN-09") as raised:
        gq.generate_section_questions(
            fake,
            section_no=section_no,
            transcript=transcript,
            blueprint_slice=[{"type": "sentence_completion", "count": 2}],
            model="m",
            rules=RULES,
        )
    assert len(fake.calls) == gq.MAX_WRITER_ATTEMPTS
    # Every retry shows the writer its own rejected answer.
    assert all("the end of week nine" in call.user for call in fake.calls[1:])
    assert raised.value.question_type == QuestionType.SENTENCE_COMPLETION


def test_a_retry_keeps_groups_that_passed_and_shows_the_rejected_ones() -> None:
    section_no, transcript = SAMPLE_TRANSCRIPTS[0]
    blueprint = [{"type": "form_completion", "count": 3}, {"type": "short_answer", "count": 2}]

    def write(**extra: Any) -> tuple[list[Any], FakeLLMClient]:
        fake = FakeLLMClient(default=_writer)
        groups = gq.generate_section_questions(
            fake,
            section_no=section_no,
            transcript=transcript,
            blueprint_slice=blueprint,
            model="m",
            rules=RULES,
            **extra,
        )
        return groups, fake

    counts = [_count(QuestionType(str(item["type"]))) for item in blueprint]
    blueprint = [{**item, "count": n} for item, n in zip(blueprint, counts, strict=True)]
    form, short = (_with_evidence(group) for group in write()[0])
    for question in short.questions:
        question.status = "validated"

    groups, fake = write(
        validator_feedback="- Question 1: solver_mismatch", last_attempt=[form, short]
    )

    assert groups[1] is short  # passed, so it is not written again
    assert groups[0].id != form.id
    assert [q.number for group in groups for q in group.questions] == list(
        range(1, sum(counts) + 1)
    )
    assert len(fake.calls) == 1
    prompt = fake.last_call.user
    assert "Question 1: solver_mismatch" in prompt
    assert "{{Q:1}}" in prompt and str(form.questions[0].id) not in prompt
    # The writer must not repeat a fact that a kept later group tests.
    assert f"Q{short.questions[0].number} (short_answer)" in prompt


def test_curly_punctuation_from_the_writer_becomes_typable() -> None:
    question = gq.GeneratedQuestion(
        prompt={"label": "The centre\u2019s hours"}, correct_answer="nine o\u2019clock"
    )
    assert question.prompt == {"label": "The centre's hours"}
    assert question.correct_answer == "nine o'clock"


Mutation = Callable[[dict[str, Any]], None]


def _set(path: str, value: Any) -> Mutation:
    def mutate(group: dict[str, Any]) -> None:
        *parents, last = path.split(".")
        target: Any = group
        for part in parents:
            target = target[int(part)] if part.isdecimal() else target[part]
        target[int(last) if last.isdecimal() else last] = value

    return mutate


@pytest.mark.parametrize(
    ("question_type", "mutate", "message"),
    [
        (QuestionType.FORM_COMPLETION, _set("type", "note_completion"), "expected form_completion"),
        (QuestionType.FORM_COMPLETION, _set("template", None), "need a template (R-GEN-15)"),
        (
            QuestionType.FORM_COMPLETION,
            _set("template", "Name: {{Q:2}} {{Q:1}} {{Q:3}}"),
            "in question order",
        ),
        (
            QuestionType.SHORT_ANSWER,
            _set("template", "{{Q:1}} {{Q:2}}"),
            "must not have a template",
        ),
        (QuestionType.SHORT_ANSWER, _set("word_limit", None), "[text_word_limit_required]"),
        (QuestionType.SHORT_ANSWER, _set("questions.0.prompt", {"stem": "Who?"}), "(R-GEN-14)"),
        (QuestionType.SHORT_ANSWER, _set("questions.1.correct_answer", ""), "is blank"),
        (QuestionType.MCQ_SINGLE, _set("options.2.key", "A"), "[option_keys_unique]"),
        (
            QuestionType.MCQ_SINGLE,
            _set("questions.0.correct_answer", "D"),
            "[correct_answer_valid_option]",
        ),
        (
            QuestionType.MCQ_SINGLE,
            lambda g: g["options"].append({"key": "D", "text": "x"}),
            "needs exactly 3 options, got 4 (R-GEN-120)",
        ),
        (
            QuestionType.MCQ_MULTI,
            _set("questions.1.prompt.stem", "Which TWO rooms?"),
            "share one stem",
        ),
        (QuestionType.MCQ_MULTI, _set("n_correct", 3), "[mcq_multi_n_correct]"),
        (
            QuestionType.MATCHING,
            lambda g: g["options"].pop(),
            "at least 4 options for 3 items, got 3 (R-GEN-141)",
        ),
        (
            QuestionType.MAP_LABELLING,
            _set("questions.1.correct_answer", "E"),
            "a different correct letter",
        ),
    ],
)
def test_checks_name_the_broken_rule(
    question_type: QuestionType, mutate: Mutation, message: str
) -> None:
    group = copy.deepcopy(_canned_group(question_type))
    mutate(group)
    generated = gq.GeneratedGroups.model_validate({"groups": [group]})
    request = gq.GroupRequest(type=question_type, count=_count(question_type))

    drafts, errors = gq.build_drafts(
        generated,
        request,
        first_number=1,
        transcript=SAMPLE_TRANSCRIPTS[0][1],
        prompt_versions={"qgen": 1},
    )

    assert drafts == []
    assert any(message in error for error in errors), errors


def test_checks_reject_the_wrong_number_of_groups() -> None:
    generated = gq.GeneratedGroups.model_validate(
        {"groups": [_canned_group(QuestionType.MCQ_SINGLE)]}
    )
    request = gq.GroupRequest(type=QuestionType.MCQ_SINGLE, count=2)
    drafts, errors = gq.build_drafts(
        generated, request, first_number=1, transcript=SAMPLE_TRANSCRIPTS[0][1], prompt_versions={}
    )
    assert drafts == [] and errors == ["Expected 2 group(s), got 1."]


@pytest.mark.parametrize(("count", "sizes"), [(2, [2]), (3, [3]), (4, [2, 2]), (5, [2, 3])])
def test_mcq_multi_counts_become_groups_of_two(count: int, sizes: list[int]) -> None:
    assert gq.group_sizes(gq.GroupRequest(type=QuestionType.MCQ_MULTI, count=count)) == sizes


@pytest.mark.parametrize(
    "blueprint",
    [
        [],
        [{"type": "form_completion", "count": 6}, {"type": "note_completion", "count": 5}],
        [{"type": "mcq_multi", "count": 1}],
        [{"type": "essay", "count": 2}],
    ],
)
def test_invalid_blueprint_slices_fail_before_any_llm_call(blueprint: list[dict[str, Any]]) -> None:
    fake = FakeLLMClient(default=_writer)
    with pytest.raises(ValueError):
        gq.generate_section_questions(
            fake,
            section_no=1,
            transcript=SAMPLE_TRANSCRIPTS[0][1],
            blueprint_slice=blueprint,
            model="m",
            rules=RULES,
        )
    assert fake.calls == []


# ---------------------------------------------------------------- copied 8-gram helper


def test_copied_ngrams_finds_runs_of_eight_words_ignoring_case_and_punctuation() -> None:
    source = "Early paper used tree bark, old rope and worn fishing nets."
    assert gq.copied_ngrams(
        "They say: EARLY paper used tree-bark, old rope and worn nets", source
    ) == ["early paper used tree bark old rope and worn"]


def test_copied_ngrams_allows_seven_words_and_merges_overlapping_runs() -> None:
    source = "one two three four five six seven eight nine ten"
    assert gq.copied_ngrams("one two three four five six seven", source) == []
    assert gq.copied_ngrams("x one two three four five six seven eight nine y", source) == [
        "one two three four five six seven eight nine"
    ]
    assert gq.copied_ngrams("three four five", source, n=3) == ["three four five"]
    with pytest.raises(ValueError):
        gq.copied_ngrams("a", source, n=0)


# ---------------------------------------------------------------- Rule Book helper


def test_every_question_type_has_its_rule_book_subsection() -> None:
    for question_type in LISTENING_TYPES:
        rules = gq.rules_for_type(question_type, RULES)
        assert any(rule.question_type == question_type for rule in rules)
    assert {rule.question_type for rule in RULES} >= LISTENING_TYPES


def test_rules_for_type_fails_when_the_rule_book_lacks_a_rule() -> None:
    partial = [rule for rule in RULES if rule.rule_id != "R-GEN-03"]
    with pytest.raises(ValueError, match="R-GEN-03"):
        gq.rules_for_type(QuestionType.MATCHING, partial)


# ---------------------------------------------------------------- pipeline node


class _State(BaseModel):
    """The §9 GenerationState fields this node uses (GenerationState is not defined yet)."""

    section_no: int
    transcript: Transcript | None = None
    blueprint_slice: list[dict[str, Any]] = [{"type": "form_completion", "count": 3}]
    validation: Any = None
    groups: list[Any] = []


generate_questions = gq.generate_questions


def test_node_puts_the_groups_in_state() -> None:
    section_no, transcript = SAMPLE_TRANSCRIPTS[0]
    state = _State(section_no=section_no, transcript=transcript)

    fake = FakeLLMClient(default=_writer)

    result = generate_questions(state, llm=fake, model="gen-model")

    assert state.groups == []
    assert [q.number for q in result.groups[0].questions] == [1, 2, 3]
    assert fake.last_call.model == "gen-model"
    assert "(None means this is the first attempt):\nNone." in fake.last_call.user


def test_node_requires_a_transcript() -> None:
    with pytest.raises(ValueError, match="transcript"):
        generate_questions(_State(section_no=1), llm=FakeLLMClient(default=_writer), model="m")


@pytest.mark.parametrize(
    ("validation", "expected"),
    [(None, ""), ("  fix Q3 ", "fix Q3"), (["a", " ", "b"], "- a\n- b")],
)
def test_validator_feedback_text(validation: object, expected: str) -> None:
    assert gq.validator_feedback_text(validation) == expected


def test_validator_feedback_text_rejects_unknown_shapes() -> None:
    with pytest.raises(TypeError):
        gq.validator_feedback_text({"reasons": ["x"]})


def test_generated_groups_reject_fields_the_writer_must_not_set() -> None:
    group = _canned_group(QuestionType.SHORT_ANSWER)
    group["questions"][0]["evidence"] = {"start_s": 0, "end_s": 1, "quote": "x"}
    with pytest.raises(ValidationError):
        gq.GeneratedGroups.model_validate({"groups": [group]})
