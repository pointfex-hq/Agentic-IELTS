"""R-17: deterministic passage checks and fake writer integration."""

from typing import TYPE_CHECKING

import pytest
from graphs.reading_generation import build_reading_graph
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from reading_models import Claim, FactSheet, PassageDraft, PassagePlan, ReadingGenerationState

from listening_core.llm.fake import FakeLLMClient
from listening_core.schemas.reading import ExamType, Paragraph, Passage, PassageText

if TYPE_CHECKING:
    from reading import NODE_REGISTRY
    from reading.check_passage import CheckedPassage, PassageCheckError, check_passage
    from reading.write_passage import write_passage
else:
    from nodes.reading import NODE_REGISTRY
    from nodes.reading.check_passage import CheckedPassage, PassageCheckError, check_passage
    from nodes.reading.write_passage import write_passage


def draft(words: int = 700, labels: str = "AB", prefix: str = "") -> PassageDraft:
    paragraphs = [
        Paragraph(label=label, text="river " * (words // len(labels))) for label in labels
    ]
    paragraphs[0].text += "river " * (words % len(labels)) + prefix
    return PassageDraft(texts=[PassageText(heading=None, paragraphs=paragraphs)])


@pytest.fixture
def state() -> ReadingGenerationState:
    return ReadingGenerationState(
        exam_type="academic",
        section_no=1,
        topic="Canals",
        plan=PassagePlan(
            exam_type="academic",
            topic="Canals",
            genre="history",
            blueprint_slice=[],
            word_target=(700, 950),
        ),
        fact_sheet=FactSheet(
            claims=[
                Claim(
                    id=str(i),
                    kind="detail",
                    text=f"The lock gates were rebuilt after the winter floods in {1900 + i}",
                )
                for i in range(14)
            ],
            planned_absent=["a", "b", "c", "d"],
            forbidden_terms=["dam", "old bridge", "reservoir"],
        ),
        passage=draft(),
    )


@pytest.mark.parametrize(
    ("bad", "rule"),
    [
        (draft(699), "passage_words"),
        (draft(951), "passage_words"),
        (draft(labels="AA"), "paragraph_labels"),
        (draft(labels="AC"), "paragraph_labels"),
        (draft(labels="Ab"), "paragraph_labels"),
        (draft(prefix="**bold**"), "markup"),
        (draft(prefix="a | b | c"), "markup"),
        (draft(prefix="• item"), "markup"),
        (draft(prefix="[pause]"), "markup"),
        (draft(prefix="\uff24\uff21\uff2d!"), "forbidden_terms"),
        (draft(prefix="Old   BRIDGE."), "forbidden_terms"),
        (draft(prefix="lock gates were rebuilt after the winter floods"), "no_verbatim_copy"),
    ],
)
def test_rejects(state: ReadingGenerationState, bad: PassageDraft, rule: str) -> None:
    state.passage = bad
    with pytest.raises(PassageCheckError, match=rf"\[{rule}\]"):
        check_passage(state)


def test_general_texts(state: ReadingGenerationState) -> None:
    state.exam_type = "general"
    state.passage = draft(600)
    with pytest.raises(PassageCheckError, match="gt_text_counts"):
        check_passage(state)
    first = state.passage.texts[0]
    first.heading = "East"
    state.passage.texts.append(PassageText(heading="West", paragraphs=[first.paragraphs.pop()]))
    checked = check_passage(state).passage
    assert isinstance(checked, CheckedPassage) and checked.word_count == 600
    state.passage.texts[1].paragraphs[0].label = "A"
    with pytest.raises(PassageCheckError, match="paragraph_labels"):
        check_passage(state)


def test_general_word_count_uses_whitespace(state: ReadingGenerationState) -> None:
    state.exam_type = "general"
    text = "A well-known long-term plan costs $4.50 at 10:30. About 1,200 people. The U.S. office."
    first = Paragraph(label="A", text=text)  # 14 words under §8.
    second = Paragraph(label="B", text="river " * 585)
    state.passage = PassageDraft(
        texts=[
            PassageText(heading="Notice", paragraphs=[first]),
            PassageText(heading="Schedule", paragraphs=[second]),
        ]
    )
    with pytest.raises(PassageCheckError, match=r"\[passage_words\].*got 599"):
        check_passage(state)
    second.text += "bank"
    checked = check_passage(state).passage
    assert isinstance(checked, CheckedPassage) and checked.word_count == 600


def test_boundaries(state: ReadingGenerationState) -> None:
    state.passage = draft(942, prefix="damage lock gates were rebuilt after the winter")
    result = check_passage(state).passage
    assert isinstance(result, CheckedPassage) and result.word_count == 950


@pytest.mark.parametrize(
    ("exam", "section", "count", "words"),
    [
        ("academic", 1, 1, 700),
        ("academic", 2, 1, 950),
        ("academic", 3, 1, 800),
        ("general", 1, 3, 600),
        ("general", 2, 2, 650),
        ("general", 3, 1, 1100),
    ],
)
def test_writer(
    state: ReadingGenerationState, exam: ExamType, section: int, count: int, words: int
) -> None:
    state.exam_type, state.section_no = exam, section
    assert state.plan
    state.plan.exam_type = exam
    texts = [
        PassageText(
            heading="Route", paragraphs=[Paragraph(label=label, text="canal " * (words // count))]
        )
        for label in "ABC"[:count]
    ]
    llm = FakeLLMClient({"PassageDraft": PassageDraft(texts=texts)})
    result = write_passage(state, llm=llm).passage
    assert isinstance(result, CheckedPassage) and isinstance(result, Passage)
    assert result.word_count == words and result.prompt_version == 1
    kind = "Academic" if exam == "academic" else "General Training"
    assert f"Section {section} of the {kind} test" in " ".join(llm.last_call.system.split())
    assert "${" not in llm.last_call.user
    assert llm.last_call.temperature == 0.8
    assert "Canals" in llm.last_call.user and "winter floods" in llm.last_call.user


def test_retry_and_resume(state: ReadingGenerationState, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delitem(NODE_REGISTRY, "plan_passage")  # the fixture is already planned
    responses = iter([draft(10, "AA", "dam"), draft()])
    llm = FakeLLMClient({"PassageDraft": lambda _: next(responses)})
    graph = build_reading_graph(
        llm=llm, checkpointer=InMemorySaver(), interrupt_before=["check_passage"]
    )
    config: RunnableConfig = {"configurable": {"thread_id": "passage"}}
    graph.invoke(state, config)
    result = graph.invoke(None, config)
    assert len(llm.calls) == 2
    assert "Previous draft:" in llm.last_call.user
    for rule in ("passage_words", "paragraph_labels", "forbidden_terms"):
        assert f"[{rule}]" in llm.last_call.user
    assert result["retry_count"] == 0
    assert isinstance(result["passage"], CheckedPassage)
    assert result["passage"].prompt_version == 1


def test_stops_after_second_failure(state: ReadingGenerationState) -> None:
    llm = FakeLLMClient({"PassageDraft": draft(10)})
    with pytest.raises(PassageCheckError, match="passage_words"):
        write_passage(state, llm=llm)
    assert len(llm.calls) == 2
