"""R-19: Reading question groups from a fake writer: dispatch, code-set fields, checks, retry."""

import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import pytest
from graphs.reading_generation import build_reading_graph
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import ValidationError
from reading_models import (
    Claim,
    DraftGroup,
    FactSheet,
    PassageDraft,
    ReadingGenerationState,
    SolverValidation,
)

from listening_core.llm.fake import FakeCall, FakeLLMClient
from listening_core.schemas.question_bank import READING_TYPES, QuestionType, WordLimit
from listening_core.schemas.reading import Paragraph, PassageText

if TYPE_CHECKING:
    from generate_questions import MAX_WRITER_ATTEMPTS, QuestionGenerationError
    from reading import NODE_REGISTRY
    from reading import generate_questions as node
else:
    from nodes.generate_questions import MAX_WRITER_ATTEMPTS, QuestionGenerationError
    from nodes.reading import NODE_REGISTRY
    from nodes.reading import generate_questions as node

LABELS = "ABCDEFGH"
COPIED = "keepers climbed the narrow stairs twice every single night"
# TODO(R-08): read this slice from seed/reading_blueprint.yaml when merged.
ACADEMIC_S1 = [
    {"type": "true_false_not_given", "count": 7},
    {
        "type": "note_completion",
        "count": 6,
        "word_limit": {"max_words": 1, "allow_number": True},
    },
]
TEMPLATE_TYPES = {
    "summary_completion",
    "summary_completion_bank",
    "note_completion",
    "table_completion",
    "flow_chart_completion",
}


def _state(*slice_: dict[str, Any], **update: Any) -> ReadingGenerationState:
    paragraphs = [
        Paragraph(label=label, text=f"Part {label}. The {COPIED} in year {1800 + i}.")
        for i, label in enumerate(LABELS)
    ]
    return ReadingGenerationState(
        exam_type="academic",
        section_no=1,
        topic="Lighthouses",
        blueprint_slice=list(slice_),
        passage=PassageDraft(texts=[PassageText(heading=None, paragraphs=paragraphs)]),
        fact_sheet=FactSheet(
            claims=[Claim(id=f"c{i}", kind="detail", text=f"Claim {i}") for i in range(14)],
            planned_absent=["w", "x", "y", "z"],
            forbidden_terms=["one", "two", "three"],
        ),
        **update,
    )


def _input(call: FakeCall, name: str) -> str:
    match = re.search(rf"^{name}: (.+)$", call.user, re.MULTILINE)
    assert match, name
    return match.group(1)


def _options(keys: list[str]) -> list[dict[str, str]]:
    return [{"key": key, "text": f"Choice number {i}"} for i, key in enumerate(keys)]


def _group(call: FakeCall) -> dict[str, Any]:
    """A correct answer to any of the question prompts."""
    kind, count = _input(call, "Question type"), int(_input(call, "Number of questions"))
    key = node.FAMILIES[QuestionType(kind)][1]
    prompts = [f"{kind} text {i}" for i in range(count)]
    group: dict[str, Any] = {"type": kind, "instructions": "Answer the questions."}
    if kind == "mcq_single":
        group["options"] = _options(list("ABCD"))
    elif kind == "mcq_multi":
        prompts = ["Which statements are correct?"] * count
        group["options"] = _options(list("ABCDE"))
    elif kind == "matching_headings":
        prompts = [f"Paragraph {label}" for label in LABELS[:count]]
        group["options"] = _options(node._ROMAN[: count + 2])
    elif kind in {"matching_features", "matching_sentence_endings", "summary_completion_bank"}:
        group["options"] = _options(list("ABCDEFGHIJ")[: count + 2])
    if "Word limit" in call.user:
        group["instructions"] += f" Write {_input(call, 'Word limit for each answer')}."
    if kind in TEMPLATE_TYPES:
        group["template"] = "\n".join(f"Cue {k}: {{{{Q:{k}}}}}" for k in range(1, count + 1))
    return {**group, "questions": [{"prompt": {key: prompt}} for prompt in prompts]}


def _with(**update: Any) -> Callable[[FakeCall], dict[str, Any]]:
    return lambda call: {**_group(call), **update}


def _run(
    state: ReadingGenerationState, response: Callable[[FakeCall], dict[str, Any]] = _group
) -> tuple[list[DraftGroup], FakeLLMClient]:
    llm = FakeLLMClient({"GeneratedGroup": response})
    groups = node.generate_questions(state, llm=llm).groups
    assert all(isinstance(group, DraftGroup) for group in groups)
    return [group for group in groups if isinstance(group, DraftGroup)], llm


def test_academic_section_1_has_13_questions() -> None:
    groups, llm = _run(_state(*ACADEMIC_S1))

    assert [(g.type.value, len(g.questions)) for g in groups] == [
        ("true_false_not_given", 7),
        ("note_completion", 6),
    ]
    questions = [question for group in groups for question in group.questions]
    assert len(questions) == 13 and all(q.number is None for q in questions)
    assert len({g.id for g in groups} | {q.id for q in questions}) == 15
    assert [o.key for o in groups[0].options or []] == ["TRUE", "FALSE", "NOT_GIVEN"]
    assert groups[1].word_limit == WordLimit(max_words=1, allow_number=True)
    gaps = re.findall(r"\{\{Q:(.+?)\}\}", groups[1].template or "")
    assert gaps == [str(q.id) for q in groups[1].questions]
    assert [g.prompt_versions for g in groups] == [{"qgen_tfng": 1}, {"qgen_completion": 1}]

    assert [call.temperature for call in llm.calls] == [0.4, 0.4]
    assert _input(llm.calls[1], "Number of the first question in this section") == "8"
    assert "true_false_not_given text 6" in llm.calls[1].user  # earlier questions
    assert "Claim 13" in llm.calls[1].user and COPIED in llm.calls[1].user
    assert all("${" not in call.user for call in llm.calls)


@pytest.mark.parametrize("kind", sorted(READING_TYPES - {QuestionType.DIAGRAM_LABEL_COMPLETION}))
def test_every_type_has_a_prompt_and_code_set_fields(kind: QuestionType) -> None:
    groups, llm = _run(_state({"type": kind.value, "count": 4}))

    assert sum(len(g.questions) for g in groups) == 4
    assert {g.type for g in groups} == {kind}
    prompt_name = node.FAMILIES[kind][0]
    assert all(g.prompt_versions == {prompt_name: 1} for g in groups)
    assert kind.value in llm.last_call.system
    is_text = kind in node._COMPLETION and kind != QuestionType.SUMMARY_COMPLETION_BANK
    expected_limit = WordLimit(max_words=2, allow_number=True) if is_text else None
    assert all(g.word_limit == expected_limit for g in groups)
    assert all((g.options is None) == is_text for g in groups)
    assert all(g.allow_reuse == (kind == QuestionType.MATCHING_INFORMATION) for g in groups)
    n_correct = 2 if kind == QuestionType.MCQ_MULTI else None
    assert all(g.n_correct == n_correct for g in groups)


def test_code_replaces_what_the_writer_says_about_fixed_fields() -> None:
    groups, _ = _run(
        _state({"type": "matching_information", "count": 3}),
        _with(options=_options(["A"]), allow_reuse=False),
    )
    assert [(o.key, o.text) for o in groups[0].options or []] == [
        (label, f"Paragraph {label}") for label in LABELS
    ]
    assert groups[0].allow_reuse

    groups, _ = _run(_state({"type": "yes_no_not_given", "count": 3}), _with(allow_reuse=True))
    assert [o.key for o in groups[0].options or []] == ["YES", "NO", "NOT_GIVEN"]
    assert not groups[0].allow_reuse


@pytest.mark.parametrize(
    ("kind", "count", "sizes"),
    [
        ("mcq_single", 3, [1, 1, 1]),
        ("mcq_multi", 2, [2]),
        ("mcq_multi", 3, [3]),
        ("mcq_multi", 5, [2, 3]),
        ("matching_headings", 6, [6]),
    ],
)
def test_blueprint_counts_become_groups(kind: str, count: int, sizes: list[int]) -> None:
    requests = node.single_groups([{"type": kind, "count": count}])
    assert [request.count for request in requests] == sizes


@pytest.mark.parametrize(
    ("slice_", "rule"),
    [
        ([{"type": "diagram_label_completion", "count": 2}], r"R-45"),
        ([{"type": "form_completion", "count": 2}], r"reading_question_type"),
        ([{"type": "mcq_multi", "count": 1}], r"mcq_multi_n_correct"),
        ([{"type": "short_answer", "count": 8}] * 2, r"question_count"),
    ],
)
def test_a_bad_blueprint_fails_before_any_llm_call(slice_: list[dict[str, Any]], rule: str) -> None:
    llm = FakeLLMClient()
    with pytest.raises(ValueError, match=rule):
        node.generate_questions(_state(*slice_), llm=llm)
    assert llm.calls == []


@pytest.mark.parametrize(
    ("kind", "update", "rule"),
    [
        ("true_false_not_given", {"options": _options(["YES", "NO", "NOT_GIVEN"])}, "tfng_options"),
        ("yes_no_not_given", {"options": _options(["YES", "NO"])}, "tfng_options"),
        ("matching_headings", {"options": _options(["i", "ii", "iii"])}, "matching_headings_extra"),
        ("matching_headings", {"options": _options(list("ABCDE"))}, "option_keys"),
        ("mcq_multi", {"options": _options(list("ABCD"))}, "mcq_options"),
        ("mcq_single", {"options": None}, "choice_options_required"),
        ("matching_sentence_endings", {"options": _options(["A", "B"])}, "extra_options"),
        ("short_answer", {"options": _options(["A"])}, "text_no_options"),
        ("short_answer", {"template": "A {{Q:1}} B {{Q:2}}"}, "template_unused"),
        ("note_completion", {"template": "Cue: {{Q:1}}"}, "template_placeholder_ref"),
        ("note_completion", {"template": "{{Q:1}} {{Q:2}}"}, "template_text"),
        ("short_answer", {"questions": [{"prompt": {"stem": "Why?"}}] * 2}, "question_prompt"),
        (
            "mcq_multi",
            {"questions": [{"prompt": {"stem": "Why?"}}, {"prompt": {"stem": "How?"}}]},
            "mcq_multi_stem",
        ),
    ],
)
def test_a_malformed_group_fails_with_its_rule_id(
    kind: str, update: dict[str, Any], rule: str
) -> None:
    with pytest.raises(ValidationError, match=rf"\[{rule}\]"):
        _run(_state({"type": kind, "count": 2}), _with(**update))


@pytest.mark.parametrize(
    ("kind", "update", "rule"),
    [
        ("short_answer", {"questions": [{"prompt": {"label": "Why?"}}]}, "question_count"),
        ("short_answer", {"instructions": "Answer briefly."}, "word_limit_text"),
        ("true_false_not_given", {"type": "yes_no_not_given"}, "question_type_matches_group"),
        (
            "true_false_not_given",
            {"questions": [{"prompt": {"statement": f"The {COPIED}."}}] * 2},
            "no_verbatim_copy",
        ),
        (
            "matching_headings",
            {"questions": [{"prompt": {"item": "Paragraph Z"}}, {"prompt": {"item": "B"}}]},
            "headings_distractors",
        ),
    ],
)
def test_a_group_that_breaks_the_request_is_asked_again_then_raises(
    kind: str, update: dict[str, Any], rule: str
) -> None:
    state = _state({"type": kind, "count": 2})
    llm = FakeLLMClient({"GeneratedGroup": _with(**update)})
    with pytest.raises(QuestionGenerationError, match=rf"\[{rule}\]"):
        node.generate_questions(state, llm=llm)
    assert len(llm.calls) == MAX_WRITER_ATTEMPTS
    assert f"[{rule}]" not in llm.calls[0].user and f"[{rule}]" in llm.calls[1].user

    answers = iter([_with(**update), _group])
    groups, _ = _run(state, lambda call: next(answers)(call))
    assert len(groups[0].questions) == 2  # the second answer was right


def test_instructions_may_not_allow_a_number_that_the_limit_forbids() -> None:
    limit = {"max_words": 2, "allow_number": False}
    state = _state({"type": "short_answer", "count": 2, "word_limit": limit})
    groups, _ = _run(state)
    assert "NO MORE THAN TWO WORDS." in groups[0].instructions
    wrong = _with(instructions="Write NO MORE THAN TWO WORDS AND/OR A NUMBER.")
    with pytest.raises(QuestionGenerationError, match=r"\[word_limit_text\]"):
        _run(state, wrong)


def test_validator_feedback_reaches_the_prompt_only_on_a_retry() -> None:
    validation = SolverValidation(passed=False, feedback=["[solver] question 3 has two answers"])
    item = {"type": "short_answer", "count": 2}
    _, first = _run(_state(item, validation=validation))
    _, second = _run(_state(item, validation=validation, retry_count=1))
    assert "question 3 has two answers" not in first.last_call.user
    assert "question 3 has two answers" in second.last_call.user


def test_graph_retry_and_checkpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    """Validator feedback loops back through the graph, and draft groups survive a resume."""
    results = iter([SolverValidation(passed=False, feedback=["too easy"]), None])

    def validate(state: ReadingGenerationState) -> ReadingGenerationState:
        result = next(results) or SolverValidation(passed=True)
        return state.model_copy(update={"validation": result})

    for name in ("plan_passage", "write_passage", "check_passage", "extract_keys_evidence"):
        monkeypatch.delitem(NODE_REGISTRY, name)
    monkeypatch.setitem(NODE_REGISTRY, "validate_solver", validate)
    llm = FakeLLMClient({"GeneratedGroup": _group})
    graph = build_reading_graph(
        llm=llm, checkpointer=InMemorySaver(), interrupt_before=["extract_keys_evidence"]
    )
    config: RunnableConfig = {"configurable": {"thread_id": "questions"}}
    graph.invoke(_state({"type": "short_answer", "count": 2}), config)
    graph.invoke(None, config)
    result = graph.invoke(None, config)

    assert ["too easy" in call.user for call in llm.calls] == [False, True]
    assert (result["status"], result["retry_count"]) == ("validated", 1)
    assert isinstance(result["groups"][0], DraftGroup)
    state = ReadingGenerationState.model_validate(result)
    assert ReadingGenerationState.model_validate_json(state.model_dump_json()) == state


def test_missing_input_is_an_error_but_a_fake_run_without_a_plan_passes_through() -> None:
    state = ReadingGenerationState(exam_type="academic", section_no=1)
    assert node.generate_questions(state, llm=FakeLLMClient()) is state
    state = _state({"type": "short_answer", "count": 2}).model_copy(update={"passage": None})
    with pytest.raises(ValueError, match="requires a passage"):
        node.generate_questions(state, llm=FakeLLMClient())
