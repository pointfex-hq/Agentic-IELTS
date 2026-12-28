"""R-24 offline integration through the registered Reading nodes."""

import json
import re
from string import ascii_uppercase
from typing import TYPE_CHECKING

import pytest
from graphs.reading_generation import build_reading_graph
from pydantic import BaseModel
from reading_models import ReadingGenerationState, SolverValidation

from listening_core.db.models import ListeningTest
from listening_core.grading.graders import grade_attempt
from listening_core.llm.fake import FakeCall, FakeLLMClient
from listening_core.schemas.answers import ChoiceAnswer, TextAnswer
from listening_core.schemas.question_bank import (
    QuestionGroup,
    QuestionType,
    TextEvidence,
    is_text_answer,
)
from listening_core.schemas.reading import (
    ExamType,
    ReadingSectionContent,
    ReadingTestContent,
)

if TYPE_CHECKING:
    from reading import NODE_REGISTRY
    from reading.check_passage import CheckedPassage
    from reading.generate_questions import FAMILIES
else:
    from nodes.reading import NODE_REGISTRY
    from nodes.reading.check_passage import CheckedPassage
    from nodes.reading.generate_questions import FAMILIES

ROMAN = ("i", "ii", "iii", "iv", "v", "vi", "vii")
SITES = ("harbour", "orchard", "meadow", "forest", "lake", "hill", "marsh", "quarry")
FEEDBACK = "solver_mismatch on the first statement"


def _quote(i: int) -> str:
    day = "Monday" if i < 2 else "Tuesday"
    return f"The {SITES[i]} opens on {day}."


def _passage(exam: ExamType, section: int) -> dict[str, object]:
    # Eight 100-word paragraphs. Two shorter texts share the labels in GT 1 and 2.
    size = 4 if exam == "general" and section < 3 else 8
    paragraphs = []
    for i, label in enumerate("ABCDEFGH"):
        details = [
            f"At marker {number} walkers follow the {SITES[i]} path towards the {landmark}."
            for number, landmark in enumerate(SITES, 1)
        ]
        text = " ".join([_quote(i), f"This is stop number {i + 1} for walkers.", *details])
        paragraphs.append({"label": label, "text": text})
    return {
        "texts": [
            {"heading": f"Route {i + 1}", "paragraphs": paragraphs[i : i + size]}
            for i in range(0, 8, size)
        ]
    }


def _field(call: FakeCall, name: str) -> str:
    match = re.search(rf"^{name}: (.+)$", call.user, re.MULTILINE)
    assert match, name
    return match[1]


def _questions(call: FakeCall) -> dict[str, object]:
    kind = QuestionType(_field(call, "Question type"))
    count = int(_field(call, "Number of questions"))
    field = FAMILIES[kind][1]
    prompts = [f"Which location is stop {i + 1}?" for i in range(count)]
    options: tuple[str, ...] = ()
    if kind == "matching_headings":
        prompts = [f"Paragraph {label}" for label in ascii_uppercase[:count]]
        options = ROMAN
    elif kind == "mcq_multi":
        prompts = ["Which two sites open on Monday?"] * count
        options = tuple("ABCDE")
    elif kind == "mcq_single":
        options = tuple("ABC")
    elif kind == "matching_features":
        options = tuple("ABCDEF")
    elif field == "statement":
        prompts = []
        for i in range(count):
            day = "Monday" if i < 2 else "Tuesday"
            when = (day, "Friday", f"{day} at noon")[i % 3]
            prompts.append(f"The {SITES[i]} opens on {when}.")
    result: dict[str, object] = {
        "type": kind,
        "instructions": "Choose the best answer.",
        "questions": [{"prompt": {field: prompt}} for prompt in prompts],
    }
    if options:
        result["options"] = [
            {"key": key, "text": f"{SITES[i].title()} access"} for i, key in enumerate(options)
        ]
    if is_text_answer(kind):
        result["instructions"] = "Write " + _field(call, "Word limit for each answer")
    if kind in {"summary_completion", "note_completion", "table_completion"}:
        result["template"] = "\n".join(f"Stop {n}: {{{{Q:{n}}}}}" for n in range(1, count + 1))
    return result


def _answer(kind: QuestionType, i: int) -> str:
    if kind == "true_false_not_given":
        return ("TRUE", "FALSE", "NOT_GIVEN")[i % 3]
    if kind == "yes_no_not_given":
        return ("YES", "NO", "NOT_GIVEN")[i % 3]
    if kind == "matching_headings":
        return ROMAN[i]
    return SITES[i] if is_text_answer(kind) else ascii_uppercase[i]


def _keys(call: FakeCall) -> dict[str, object]:
    group = json.loads(call.user.split("<questions>")[1].split("</questions>")[0])
    return {
        "questions": [
            {
                "number": i + 1,
                "correct_answer": _answer(QuestionType(group["type"]), i),
                "paragraph": ascii_uppercase[i],
                "quote": _quote(i),
                "difficulty": 2,
                "distractor_note": "Opening hours are not specified.",
            }
            for i in range(len(group["questions"]))
        ]
    }


def _groups(state: ReadingGenerationState) -> list[QuestionGroup]:
    groups = [g for g in state.groups if isinstance(g, QuestionGroup)]
    assert groups and len(groups) == len(state.groups)
    return groups


# TODO(R-22): replace when merged with the registered solver and its response model.
class _Answers(BaseModel):
    answers: list[ChoiceAnswer | TextAnswer]


def _run(
    monkeypatch: pytest.MonkeyPatch, exam: ExamType, section: int, failures: int = 0
) -> ReadingGenerationState:
    llm = FakeLLMClient(
        {
            "FactSheet": {
                "claims": [
                    {"id": str(i), "kind": "detail", "text": f"Route {i} admits walkers."}
                    for i in range(14)
                ],
                "planned_absent": ["Hours", "Fees", "Guides", "Dogs"],
                "forbidden_terms": ["tunnel", "bicycle", "taxi"],
            },
            "PassageDraft": _passage(exam, section),
            "GeneratedGroup": _questions,
            "GroupKeys": _keys,
        }
    )
    saved: list[int] = []

    # TODO(R-21): replace when merged. Check real R-20 offsets in the interim.
    def verify(state: ReadingGenerationState) -> ReadingGenerationState:
        assert state.passage
        paragraphs = {p.label: p.text for t in state.passage.texts for p in t.paragraphs}
        for group in _groups(state):
            for question in group.questions:
                evidence = question.evidence
                assert isinstance(evidence, TextEvidence)
                assert (
                    paragraphs[evidence.paragraph][evidence.start_char : evidence.end_char]
                    == evidence.quote
                )
        state.validation = SolverValidation(passed=True)
        return state

    def solve(state: ReadingGenerationState) -> ReadingGenerationState:
        assert state.validation and state.validation.passed, state.validation
        groups = _groups(state)
        questions = [q for group in groups for q in group.questions]
        answers = [
            TextAnswer(text=_answer(g.type, i))
            if is_text_answer(g.type)
            else ChoiceAnswer(choice=_answer(g.type, i))
            for g in groups
            for i in range(len(g.questions))
        ]
        passed = True
        for model in ("solver", "skeptic"):
            if model == "skeptic" and state.retry_count < failures:
                answers[0] = ChoiceAnswer(choice="FALSE")
            llm.add(_Answers, _Answers(answers=answers))
            reply = llm.generate_structured(
                _Answers,
                model,
                json.dumps([q.prompt for q in questions]),
                model=model,
                temperature=0,
                max_tokens=1000,
            )
            grades = grade_attempt(
                groups, {q.id: a for q, a in zip(questions, reply.answers, strict=True)}
            )
            passed &= all(g.is_correct for g in grades)
        state.validation = SolverValidation(passed=passed, feedback=[] if passed else [FEEDBACK])
        return state

    # TODO(R-23): replace when merged with transactional bank and assembly fixtures.
    def save(state: ReadingGenerationState) -> ReadingGenerationState:
        assert state.validation and state.validation.passed
        for group in _groups(state):
            for question in group.questions:
                question.status = "validated"
        saved.append(state.section_no)
        return state

    if "verify_evidence" not in NODE_REGISTRY:
        monkeypatch.setitem(NODE_REGISTRY, "verify_evidence", verify)
    monkeypatch.setitem(NODE_REGISTRY, "validate_solver", solve)
    monkeypatch.setitem(NODE_REGISTRY, "save_to_bank", save)
    graph = build_reading_graph(llm=llm)
    result = ReadingGenerationState.model_validate(
        graph.invoke(ReadingGenerationState(exam_type=exam, section_no=section))
    )
    assert result.retry_count == min(2, failures)
    assert saved == ([] if failures == 3 else [section])
    assert sum(c.schema_name == "_Answers" for c in llm.calls) == 2 * (result.retry_count + 1)
    if failures:
        writers = [c for c in llm.calls if c.schema_name == "GeneratedGroup"]
        assert FEEDBACK not in writers[0].user and FEEDBACK in writers[-1].user
    return result


@pytest.mark.parametrize("exam", ["academic", "general"])
def test_draft(monkeypatch: pytest.MonkeyPatch, exam: ExamType) -> None:
    # TODO(R-23): replace when merged. Assemble in memory only.
    sections: list[ReadingSectionContent] = []
    number = 0
    for section in (1, 2, 3):
        state = _run(monkeypatch, exam, section)
        assert state.status == "validated" and isinstance(state.passage, CheckedPassage)
        groups = _groups(state)
        for group in groups:
            for question in group.questions:
                number += 1
                question.number = number
                assert question.status == "validated"
        sections.append(
            ReadingSectionContent(
                section_no=section,
                instructions="Read the texts.",
                passage=state.passage,
                groups=groups,
            )
        )
    draft = ListeningTest(title="Walking routes", module="reading", exam_type=exam, status="draft")
    content = ReadingTestContent(title=draft.title, exam_type=exam, sections=sections)
    checked = ReadingTestContent.model_validate_json(content.model_dump_json())
    assert (draft.module, draft.status, draft.exam_type) == ("reading", "draft", checked.exam_type)
    assert 2150 <= sum(s.passage.word_count for s in checked.sections) <= 2750
    assert [sum(len(g.questions) for g in s.groups) for s in checked.sections] == [13, 13, 14]
    assert [q.number for s in checked.sections for g in s.groups for q in g.questions] == list(
        range(1, 41)
    )


def test_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _run(monkeypatch, "academic", 1, 1).status == "validated"


def test_needs_human(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _run(monkeypatch, "academic", 1, 3).status == "needs_human"
