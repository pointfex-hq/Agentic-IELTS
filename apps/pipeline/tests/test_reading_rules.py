"""R-21 verification, using small groups and the two original R-04 tests."""

from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

import pytest
from reading_models import (
    DraftGroup,
    DraftQuestion,
    PassageDraft,
    ReadingGenerationState,
    SolverValidation,
)
from validation import reading_rules as rules

from listening_core.reading.passage_rules import word_count
from listening_core.schemas.question_bank import (
    Option,
    Question,
    QuestionGroup,
    QuestionType,
    TextEvidence,
    WordLimit,
)
from listening_core.schemas.reading import ExamType, Paragraph, PassageText, ReadingTestContent

if TYPE_CHECKING:
    from reading import NODE_REGISTRY
    from reading.extract_keys_evidence import KeyedGroup
    from reading.verify_evidence import verify_evidence
else:
    from nodes.reading import NODE_REGISTRY
    from nodes.reading.extract_keys_evidence import KeyedGroup
    from nodes.reading.verify_evidence import verify_evidence

FIXTURES = Path(__file__).resolve().parents[3] / "libs/core/tests/fixtures/reading"
T = QuestionType


def _fixture(exam: ExamType = "academic") -> ReadingTestContent:
    path = FIXTURES / f"valid_{exam}_test.json"
    return ReadingTestContent.model_validate_json(path.read_bytes())


def _section(kind: QuestionType, exam: ExamType = "academic") -> rules.Section:
    for section in _fixture(exam).sections:
        for group in section.groups:
            if group.type == kind:
                return rules.Section(exam, section.section_no, section.passage.texts, [group])
    raise AssertionError(kind)


def _completion() -> rules.Section:
    text = "The baker\u2019s   hall has 12 seats beside the counter."
    kind = T.SENTENCE_COMPLETION
    q = Question(
        id=UUID(int=1),
        number=None,
        type=kind,
        prompt={"label": "The room has space for"},
        correct_answer="12 seats",
        accepted_answers=["12 seats", "SEATS"],
        evidence=TextEvidence(
            paragraph="A", quote="BAKER'S hall", start_char=0, end_char=1, role="supports"
        ),
    )
    group = QuestionGroup(
        id=UUID(int=2),
        type=kind,
        instructions="One word and/or a number.",
        word_limit=WordLimit(max_words=1, allow_number=True),
        options=None,
        n_correct=None,
        template=None,
        image_key=None,
        questions=[q],
    )
    paragraphs = [Paragraph(label="A", text=text), Paragraph(label="B", text="by the river")]
    return rules.Section(
        "academic",
        1,
        [PassageText(heading=None, paragraphs=paragraphs)],
        [group],
        [{"type": kind.value, "count": 1}],
    )


def _evidence(q: Question) -> TextEvidence:
    assert isinstance(q.evidence, TextEvidence)
    return q.evidence


@pytest.mark.parametrize("exam", ["academic", "general"])
def test_full_test_and_isolated_mutation(exam: ExamType) -> None:
    test = _fixture(exam)
    # R-04 deliberately uses short passages. Verify the real checks before
    # extending only the last paragraph of each section in a private copy.
    errors = rules.validate_test(test)
    assert len(errors) == 4 and all(e.startswith("[passage_words]") for e in errors)
    for section, target in zip(test.sections, (750, 750, 850), strict=True):
        passage = section.passage
        passage.texts[-1].paragraphs[-1].text += " river" * (target - word_count(passage.texts))
        passage.word_count = target
    assert rules.validate_test(test) == []
    changed = test.model_copy(deep=True)
    q = changed.sections[0].groups[0].questions[0]
    _evidence(q).quote = "A quote never written here."
    errors = rules.validate_test(changed)
    assert len(errors) == 1 and errors[0].startswith("[quote_in_paragraph]")
    assert rules.validate_test(test) == []


def test_quote_must_be_in_the_named_paragraph() -> None:
    section = _completion()
    assert rules.quote_in_paragraph(section) == []
    _evidence(section.groups[0].questions[0]).paragraph = "B"
    assert rules.quote_in_paragraph(section)[0].startswith("[quote_in_paragraph]")
    section.texts[0].paragraphs[1].text = "The baker's hall"
    assert rules.quote_in_paragraph(section) == []


@pytest.mark.parametrize("bad", ["missing", "beside the counter", ""])
def test_every_accepted_answer_must_fit_and_be_present(bad: str) -> None:
    section = _completion()
    assert rules.answer_in_passage(section) == []
    section.groups[0].questions[0].accepted_answers.append(bad)
    assert rules.answer_in_passage(section)[0].startswith("[answer_in_passage]")


@pytest.mark.parametrize("answer", ["12 seats.", " 12 Seats!", "baker's,"])
def test_outer_punctuation_of_an_answer_does_not_count(answer: str) -> None:
    section = _completion()
    section.groups[0].questions[0].accepted_answers = [answer]
    assert rules.answer_in_passage(section) == []


def test_messages_name_the_position_that_the_question_writer_sees() -> None:
    fixture = _fixture().sections[0]
    group = next(g for g in fixture.groups if g.type == T.TRUE_FALSE_NOT_GIVEN)
    for q in group.questions:
        q.number = None
    first = _completion().groups[0]
    section = rules.Section("academic", 1, fixture.passage.texts, [first, group])
    size, target = len(group.questions), group.questions[1]
    names = section.names
    assert names[target.id] == f"Q3 (true_false_not_given 2 of {size}, {target.id})"
    assert names[group.id] == f"group Q2-Q{size + 1} (true_false_not_given, {group.id})"
    assert names[first.id] == f"group Q1 (sentence_completion, {first.id})"
    _evidence(target).quote = "A quote never written here."
    assert any(f"] {names[target.id]}: quote" in e for e in rules.quote_in_paragraph(section))
    target.number = 27  # a numbered question keeps its final number
    assert section.names[target.id].startswith("Q27 (")


@pytest.mark.parametrize("kind", [T.TRUE_FALSE_NOT_GIVEN, T.YES_NO_NOT_GIVEN])
def test_mix_starts_at_six_and_checks_both_bounds(kind: QuestionType) -> None:
    section = _section(kind)
    group = section.groups[0]
    assert rules.tfng_mix(section) == []
    slots = group.questions
    positive = next(q for q in slots if q.correct_answer in ("TRUE", "YES"))
    group.questions = [positive] * 5
    assert rules.tfng_mix(section) == []
    group.questions = slots + [positive] * 2  # 4 of 8 is allowed
    assert rules.tfng_mix(section) == []
    group.questions.append(positive)  # 5 of 9, other keys still occur twice
    assert rules.tfng_mix(section)[0].startswith("[tfng_mix]")
    group.questions = [*slots[:5], slots[0]]
    assert rules.tfng_mix(section)[0].startswith("[tfng_mix]")


@pytest.mark.parametrize("kind", [T.TRUE_FALSE_NOT_GIVEN, T.YES_NO_NOT_GIVEN])
def test_evidence_roles_and_not_given_note(kind: QuestionType) -> None:
    section = _section(kind)
    assert rules.evidence_role(section) == []
    for q in section.groups[0].questions:
        ev = _evidence(q)
        original = ev.role
        ev.role = "supports" if original != "supports" else "contradicts"
        assert rules.evidence_role(section)[0].startswith("[evidence_role]")
        ev.role = original
    anchor = next(q for q in section.groups[0].questions if q.correct_answer == "NOT_GIVEN")
    anchor.distractor_note = "  "
    assert rules.evidence_role(section)[0].startswith("[evidence_role]")


@pytest.mark.parametrize("kind", [T.TRUE_FALSE_NOT_GIVEN, T.MCQ_MULTI, T.SUMMARY_COMPLETION_BANK])
def test_order_by_number_then_draft_order(kind: QuestionType) -> None:
    section = _section(kind)
    group = section.groups[0]
    group.questions.reverse()
    assert rules.group_order(section) == []
    for q in group.questions:
        q.number = None
    assert rules.group_order(section)[0].startswith("[group_order]")


def test_matching_is_exempt_from_passage_order() -> None:
    section = _section(T.MATCHING_HEADINGS)
    section.groups[0].questions.reverse()
    for q in section.groups[0].questions:
        q.number = None
    assert rules.group_order(section) == []


@pytest.mark.parametrize("field", ["statement", "option", "template"])
def test_copied_words_threshold(field: str) -> None:
    section = _completion()
    group = section.groups[0]
    words = "One two three four five six seven eight"
    section.texts[0].paragraphs[0].text = words
    for size in (7, 8):
        text = ", ".join(words.upper().split()[:size])
        if field == "option":
            group.options = [Option(key="A", text=text)]
        elif field == "template":
            group.template = text
        else:
            group.questions[0].prompt = {"statement": text}
        errors = rules.no_verbatim_copy(section)
        if size == 7:
            assert not errors
        else:
            assert errors[0].startswith("[no_verbatim_copy]")


@pytest.mark.parametrize("problem", ["too few", "same opening", "same paragraph"])
def test_headings_need_spares_unique_openings_and_items(problem: str) -> None:
    section = _section(T.MATCHING_HEADINGS)
    group = section.groups[0]
    assert group.options
    assert rules.headings_distractors(section) == []
    if problem == "too few":
        group.options.pop()
    elif problem == "same opening":
        group.options[0].text = "Four steps to a decision"
        group.options[1].text = "FOUR steps to a solution"
    else:
        group.questions[1].prompt = group.questions[0].prompt
    assert rules.headings_distractors(section)[0].startswith("[headings_distractors]")


@pytest.mark.parametrize(
    ("first", "second", "shared"),
    [
        ("Why the city's oldest bridge closed", "Why the city's newest road opened", None),
        ("Why the city\u2019s oldest bridge closed", "Why the city's newest road opened", None),
        ("How a well-known baker began", "How a well-known painter began", None),
        ("A half-day trip north", "A half-day trip south", None),
        (
            "Why the city's oldest bridge closed",
            "Why the city\u2019s OLDEST road opened",
            "why the city's oldest",
        ),
        (
            "A half-day trip north by boat",
            "A half\u2011day trip north on foot",
            "a half-day trip north",
        ),
    ],
)
def test_headings_compare_four_whole_words(first: str, second: str, shared: str | None) -> None:
    section = _section(T.MATCHING_HEADINGS)
    options = section.groups[0].options
    assert options
    options[0].text, options[2].text = first, second
    errors = rules.headings_distractors(section)
    if shared is None:
        assert errors == []
    else:
        (error,) = errors
        keys = f"{options[0].key}, {options[2].key}"
        assert f"headings {keys} share their first four words {shared!r}" in error


@pytest.mark.parametrize(("kind", "low", "high"), [(T.MCQ_SINGLE, 3, 4), (T.MCQ_MULTI, 5, 7)])
def test_mcq_options(kind: QuestionType, low: int, high: int) -> None:
    section = _section(kind)
    group = section.groups[0]
    for size in (low - 1, low, high, high + 1):
        group.options = [Option(key=str(i), text=f"Option {i}") for i in range(size)]
        if low <= size <= high:
            assert rules.mcq_options(section) == []
        else:
            assert rules.mcq_options(section)[0].startswith("[mcq_options]")
    assert group.options
    group.options.pop()
    group.options[1].text = " OPTION   0 "
    assert rules.mcq_options(section)[0].startswith("[mcq_options]")


def test_odd_multi_allocation_uses_pairs_and_a_final_triple() -> None:
    section = _section(T.MCQ_MULTI)
    pair = section.groups[0]
    triple = pair.model_copy(deep=True)
    triple.questions.append(triple.questions[0].model_copy())
    triple.n_correct = 3
    planned = replace(section, groups=[pair, triple], blueprint=[{"type": "mcq_multi", "count": 5}])
    assert rules.question_count(planned) == []
    assert rules.question_count(replace(planned, groups=[triple, pair]))[0].startswith(
        "[question_count]"
    )


def test_blueprint_checks_each_group_even_if_total_matches() -> None:
    fixture = _fixture().sections[1]
    blueprint = [
        {"type": "mcq_single", "count": 3},
        {"type": "mcq_multi", "count": 2},
        {"type": "table_completion", "count": 4},
        {"type": "flow_chart_completion", "count": 4},
    ]
    section = rules.Section("academic", 2, fixture.passage.texts, fixture.groups, blueprint)
    assert rules.question_count(section) == []
    fixture.groups[-1].questions.pop()
    assert rules.question_count(section)[0].startswith("[question_count]")
    fixture.groups[-2].questions.append(fixture.groups[-2].questions[0])
    assert rules.question_count(section)[0].startswith("[question_count]")


@pytest.mark.parametrize(
    ("exam", "number", "low", "high"),
    [
        ("academic", 1, 700, 950),
        ("general", 1, 600, 800),
        ("general", 2, 650, 850),
        ("general", 3, 800, 1100),
    ],
)
def test_section_words(exam: ExamType, number: int, low: int, high: int) -> None:
    section = replace(_completion(), exam_type=exam, section_no=number)
    for size in (low - 1, low, high, high + 1):
        section.texts[0].paragraphs = [Paragraph(label="A", text="river " * size)]
        if low <= size <= high:
            assert rules.passage_words(section) == []
        else:
            assert rules.passage_words(section)[0].startswith("[passage_words]")


@pytest.mark.parametrize("total", [2149, 2150, 2750, 2751])
def test_total_uses_real_words_even_if_cached_counts_are_stale(total: int) -> None:
    test = _fixture()
    third = 750 if total < 2500 else 950
    for section, size in zip(
        test.sections, [(total - third) // 2, (total - third + 1) // 2, third], strict=True
    ):
        section.passage.texts[0].paragraphs = [Paragraph(label="A", text="river " * size)]
    if 2150 <= total <= 2750:
        assert rules.passage_words(test) == []
    else:
        assert rules.passage_words(test)[0].startswith("[passage_words]")


@pytest.mark.parametrize("label", ["A", "C", "b"])
def test_paragraph_labels_continue_between_texts(label: str) -> None:
    section = _completion()
    first, second = section.texts[0].paragraphs
    texts = [PassageText(heading=p.label, paragraphs=[p]) for p in (first, second)]
    section = replace(section, texts=texts, exam_type="general")
    assert rules.paragraph_labels(section) == []
    second.label = label
    assert rules.paragraph_labels(section)[0].startswith("[paragraph_labels]")


def _state() -> ReadingGenerationState:
    section = _completion()
    section.texts[0].paragraphs[-1].text += " river" * (700 - word_count(section.texts))
    return ReadingGenerationState(
        exam_type="academic",
        section_no=1,
        passage=PassageDraft(texts=list(section.texts)),
        groups=[section.groups[0]],
        blueprint_slice=[dict(item) for item in section.blueprint],
    )


def test_planner_only_run_is_distinct_from_validating_an_empty_section() -> None:
    state = _state()
    state.groups = []
    assert verify_evidence(state) is state
    section = replace(_completion(), groups=[])
    assert rules.question_count(section)[0].startswith("[question_count]")


def test_registered_node_maps_offsets_and_replaces_old_feedback_without_mutating() -> None:
    assert NODE_REGISTRY["verify_evidence"] is verify_evidence
    state = _state()
    state.validation = SolverValidation(passed=False, feedback=["old feedback"])
    before = state.model_dump()
    result = verify_evidence(state)
    assert state.model_dump() == before
    assert result.validation == SolverValidation(passed=True)
    group = result.groups[0]
    assert isinstance(group, QuestionGroup) and result.passage
    ev = _evidence(group.questions[0])
    body = result.passage.texts[0].paragraphs[0].text
    assert body[ev.start_char : ev.end_char] == "baker\u2019s   hall"


def test_node_requests_a_single_reask_and_recognises_exhausted_r20_retry() -> None:
    state = _state()
    group = state.groups[0]
    assert isinstance(group, QuestionGroup)
    q = group.questions[0]
    _evidence(q).quote = "Absent quote"
    result = verify_evidence(state)
    assert result.validation and not result.validation.passed
    (error,) = result.validation.feedback
    assert error.startswith("[quote_in_paragraph]") and "re-ask once" in error
    assert f"Q1 (sentence_completion 1 of 1, {q.id})" in error
    assert result.retry_count == 0
    keyed = KeyedGroup(**group.model_dump(), validation={q.id: {"error": "evidence_not_found"}})
    state.groups = [keyed]
    result = verify_evidence(state)
    assert result.validation and not result.validation.passed
    (error,) = result.validation.feedback
    assert "flag after re-ask" in error and "re-ask once" not in error
    assert result.groups == [keyed] and result.retry_count == 0


def test_node_names_draft_questions_that_have_no_evidence_yet() -> None:
    state = _state()
    keyed = state.groups[0]
    q = DraftQuestion(id=UUID(int=8), type=T.MCQ_SINGLE, prompt={"stem": "Why?"})
    draft = DraftGroup(
        id=UUID(int=9),
        type=T.MCQ_SINGLE,
        instructions="Choose the correct letter.",
        word_limit=None,
        options=[Option(key=k, text=k) for k in "ABC"],
        n_correct=None,
        allow_reuse=False,
        template=None,
        questions=[q],
        prompt_versions={},
    )
    result = verify_evidence(state.model_copy(update={"groups": [keyed, draft]}))
    assert result.validation == SolverValidation(
        passed=False,
        feedback=[
            f"[quote_in_paragraph] Q2 (mcq_single 1 of 1, {q.id}): no evidence yet, re-ask once"
        ],
    )


def test_node_reports_all_failed_rules_together() -> None:
    state = _state()
    group = state.groups[0]
    assert isinstance(group, QuestionGroup)
    q = group.questions[0]
    _evidence(q).paragraph = "Z"
    q.accepted_answers.append("unknown")
    state.blueprint_slice[0]["count"] = 2
    result = verify_evidence(state)
    assert result.validation and not result.validation.passed
    assert {m.split()[0] for m in result.validation.feedback} == {
        "[answer_in_passage]",
        "[quote_in_paragraph]",
        "[question_count]",
    }
