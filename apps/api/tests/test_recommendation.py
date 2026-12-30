import json
from collections.abc import Callable, Iterator
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.deps import Cursor
from app.services.progress import update_progress
from app.services.recommendation import (
    MAX_SETS,
    READING_TIPS,
    STATIC_TIPS,
    PracticeSet,
    StudyTip,
    TipStats,
    TipWriter,
    TypeStats,
    choose_type,
    default_tip_writer,
    load_tip_prompt,
    pick_sets,
    render_tip_prompt,
    tip_cache_key,
    tip_stats,
    top_error_tag,
)
from listening_core.llm.fake import FakeCall, FakeLLMClient
from listening_core.schemas.feedback import ErrorTag
from listening_core.schemas.question_bank import QuestionType

from .conftest import SeededTest, as_user, assert_no_private_data

FORM = QuestionType.FORM_COMPLETION
MCQ = QuestionType.MCQ_SINGLE
MATCHING = QuestionType.MATCHING
MAP = QuestionType.MAP_LABELLING
PATH = "/api/v1/me/recommendations"
TIP = "Track each item on the list as the speaker moves on. Underline the key word of each item."


# --------------------------------------------------------------------------- selection


def test_a_new_learner_gets_the_least_practiced_type() -> None:
    assert choose_type([MCQ, MATCHING, FORM], {}) == (FORM, "least_practiced")  # type order


def test_the_weakest_type_counts_from_ten_answers() -> None:
    stats = {
        FORM: TypeStats(attempted=20, correct=18),
        MCQ: TypeStats(attempted=10, correct=4),
        MATCHING: TypeStats(attempted=12, correct=3),  # 25 %, the weakest
        MAP: TypeStats(attempted=9, correct=0),  # 0 %, but only 9 answers
    }
    assert choose_type([FORM, MCQ, MATCHING, MAP], stats) == (MATCHING, "weakest_type")


def test_without_ten_answers_of_any_type_the_least_practiced_wins() -> None:
    stats = {FORM: TypeStats(9, 1), MCQ: TypeStats(3, 3), MATCHING: TypeStats(3, 0)}
    assert choose_type([FORM, MCQ, MATCHING], stats) == (MCQ, "least_practiced")  # tie: order
    assert choose_type([FORM, MCQ, MATCHING, MAP], stats) == (MAP, "least_practiced")


def test_only_types_with_an_open_set_count() -> None:
    stats = {MATCHING: TypeStats(10, 1), FORM: TypeStats(10, 6)}
    assert choose_type([FORM, MCQ], stats) == (FORM, "weakest_type")  # no open matching set
    assert choose_type([], stats) is None


def test_equal_accuracy_follows_the_type_order() -> None:
    stats = {MATCHING: TypeStats(10, 5), FORM: TypeStats(20, 10)}
    assert choose_type([MATCHING, FORM], stats) == (FORM, "weakest_type")


def test_pick_sets_keeps_the_newest_first_order_and_the_cap() -> None:
    sets = [PracticeSet(uuid4(), n, (FORM, MATCHING) if n % 2 else (FORM,)) for n in (1, 2, 3, 4)]
    sets += [PracticeSet(uuid4(), 1, (MATCHING,)), PracticeSet(uuid4(), 2, (MATCHING,))]
    assert pick_sets(sets, MATCHING) == [sets[0], sets[2], sets[4]]
    assert len(pick_sets(sets, FORM)) == MAX_SETS == 3
    assert pick_sets(sets, MAP) == []


def test_top_error_tag() -> None:
    assert top_error_tag({}) is None
    assert top_error_tag({"spelling": 2, "blank": 5}) == ErrorTag.BLANK
    assert top_error_tag({"blank": 3, "spelling": 3}) == ErrorTag.SPELLING  # tie: tag order
    assert top_error_tag({"no_such_tag": 9}) is None


def test_tip_stats_round_accuracy_and_hide_it_below_ten_answers() -> None:
    assert tip_stats(FORM, None, None) == TipStats(FORM, None, None)
    assert tip_stats(FORM, TypeStats(9, 2), ErrorTag.BLANK) == TipStats(FORM, None, ErrorTag.BLANK)
    assert tip_stats(FORM, TypeStats(12, 5), None).accuracy_pct == 40  # 41.7 %
    assert tip_stats(FORM, TypeStats(20, 17), None).accuracy_pct == 80  # 85 % rounds to even
    assert tip_stats(FORM, TypeStats(10, 10), None).accuracy_pct == 100


# --------------------------------------------------------------------------- tip


def test_study_tip_is_one_or_two_short_sentences() -> None:
    assert StudyTip(tip="  Listen   for synonyms.\n Note them down. ").tip == (
        "Listen for synonyms. Note them down."
    )
    assert StudyTip(tip="Listen for words like e.g. or i.e. in the question.").tip
    for bad in ("   ", "a" * 301, "One. Two. Three."):
        with pytest.raises(ValidationError):
            StudyTip(tip=bad)


def test_every_static_tip_is_a_valid_tip() -> None:
    assert set(STATIC_TIPS) == {*ErrorTag, None}
    for tip in STATIC_TIPS.values():
        assert StudyTip(tip=tip).tip == tip


def test_reading_fallbacks_cover_every_tag_and_preserve_listening() -> None:
    writer = TipWriter(None, model="")
    assert set(READING_TIPS) == {*ErrorTag, None}
    for tag, expected in READING_TIPS.items():
        reading = TipStats(MCQ, None, tag, module="reading")
        assert writer.tip(reading) == StudyTip(tip=expected).tip
        assert writer.tip(TipStats(MCQ, None, tag)) == STATIC_TIPS[tag]
        for word in ("audio", "transcript", "listen", "speaker", "recording"):
            assert word not in expected.lower()


def test_reading_and_listening_tips_do_not_share_prompts_or_cache_entries() -> None:
    listening = TipStats(MCQ, 30, ErrorTag.DISTRACTOR_TRAP)
    reading = TipStats(MCQ, 30, ErrorTag.DISTRACTOR_TRAP, module="reading")
    passage_tip = "Read the passage carefully. Check each option against the text."

    def reply(call: FakeCall) -> dict[str, str]:
        return {"tip": passage_tip if "IELTS Reading" in call.system else TIP}

    llm = FakeLLMClient({"StudyTip": reply})
    writer = TipWriter(llm, model="fake-explainer")
    assert writer.tip(listening) == TIP
    assert writer.tip(reading) == passage_tip
    assert writer.tip(reading) == passage_tip
    assert len(llm.calls) == 2
    assert "speaker" not in llm.calls[1].user
    assert tip_cache_key(reading) != tip_cache_key(listening)


def test_tip_prompt_gets_only_labels_and_numbers() -> None:
    system, user = render_tip_prompt(TipStats(MATCHING, 30, ErrorTag.DISTRACTOR_TRAP))
    assert user == (
        "Question type: matching\n"
        "Correct answers of this type: about 30%\n"
        "Most common mistake: distractor trap (a detail the speaker mentioned and then "
        "corrected or ruled out)"
    )
    assert "$" not in system and "user-prompt" not in system
    _, new = render_tip_prompt(TipStats(FORM, None, None))
    assert new == (
        "Question type: form completion\n"
        "Correct answers of this type: not enough answers yet\n"
        "Most common mistake: none yet"
    )


def test_tip_prompt_header_and_cache_key() -> None:
    assert load_tip_prompt().version == "tip.v1"
    assert tip_cache_key(TipStats(MATCHING, 30, ErrorTag.BLANK)) == "tip.v1:matching:30:blank"
    assert tip_cache_key(TipStats(FORM, None, None)) == "tip.v1:form_completion:-:-"


def test_tip_writer_uses_the_llm_and_caches_by_the_stats() -> None:
    llm = FakeLLMClient({"StudyTip": {"tip": TIP}})
    writer = TipWriter(llm, model="fake-explainer")
    stats = TipStats(MATCHING, 30, ErrorTag.DISTRACTOR_TRAP)
    assert writer.tip(stats) == TIP
    assert writer.tip(stats) == TIP
    assert len(llm.calls) == 1  # cached
    assert writer.tip(TipStats(MATCHING, 40, ErrorTag.DISTRACTOR_TRAP)) == TIP
    assert len(llm.calls) == 2
    call = llm.calls[0]
    assert (call.model, call.temperature) == ("fake-explainer", 0.3)


def test_tip_writer_falls_back_to_the_static_tip() -> None:
    stats = TipStats(MATCHING, 30, ErrorTag.PARAPHRASE_MISS)
    expected = STATIC_TIPS[ErrorTag.PARAPHRASE_MISS]

    def fail(call: FakeCall) -> dict[str, str]:
        raise RuntimeError("provider down")

    assert TipWriter(None, model="fake").tip(stats) == expected
    assert TipWriter(FakeLLMClient(), model="").tip(stats) == expected  # no model, no calls
    assert TipWriter(FakeLLMClient({"StudyTip": fail}), model="fake").tip(stats) == expected
    too_long = FakeLLMClient({"StudyTip": {"tip": "One. Two. Three."}})
    assert TipWriter(too_long, model="fake").tip(stats) == expected
    assert TipWriter(None, model="").tip(TipStats(FORM, None, None)) == STATIC_TIPS[None]

    reading = TipStats(MCQ, 30, ErrorTag.PARAPHRASE_MISS, module="reading")
    failed = TipWriter(FakeLLMClient({"StudyTip": fail}), model="fake")
    assert failed.tip(reading) == READING_TIPS[ErrorTag.PARAPHRASE_MISS]


# --------------------------------------------------------------------------- endpoint


@pytest.fixture
def tips(client: TestClient) -> Iterator[Callable[[TipWriter], None]]:
    app = cast(FastAPI, client.app)

    def use(writer: TipWriter) -> None:
        app.dependency_overrides[default_tip_writer] = lambda: writer

    use(TipWriter(None, model=""))
    yield use
    app.dependency_overrides.pop(default_tip_writer, None)


@pytest.fixture
def published(db: Cursor, make_test: Callable[..., SeededTest]) -> Callable[..., SeededTest]:
    """Published tests, oldest first, each newer than the one before. Every section has a
    form_completion and an mcq_single group; ``matching`` turns the mcq_single group of those
    sections into a matching group. Tests already in the database are hidden (rolled back)."""
    db.execute("UPDATE tests SET status='draft' WHERE status='published'")
    made = 0

    def create(*, matching: tuple[int, ...] = (), **kwargs: Any) -> SeededTest:
        nonlocal made
        made += 1
        seeded = make_test(**kwargs)
        db.execute(
            "UPDATE tests SET created_at=now() + make_interval(mins => %s) WHERE id=%s",
            (made, seeded.id),
        )
        db.execute(
            """UPDATE question_groups g SET type='matching' FROM sections s
            WHERE g.section_id=s.id AND s.test_id=%s AND s.section_no=ANY(%s)
            AND g.type='mcq_single'""",
            (seeded.id, list(matching)),
        )
        return seeded

    return create


def _attempt(
    db: Cursor,
    user: UUID,
    seeded: SeededTest,
    sections: list[int],
    *,
    status: str = "submitted",
) -> UUID:
    db.execute(
        """INSERT INTO attempts(user_id,test_id,mode,section_nos,status,started_at,submitted_at)
        VALUES (%s,%s,'practice',%s,%s,now(),now()) RETURNING id""",
        (user, seeded.id, sections, status),
    )
    row = db.fetchone()
    assert row is not None
    return UUID(str(row["id"]))


def _answer_all(db: Cursor, attempt: UUID, seeded: SeededTest, *, correct: set[UUID]) -> None:
    """Answers every question of the attempt's sections, tags the wrong ones, records progress:
    wrong choice answers get distractor_trap, wrong text answers spelling."""
    db.execute("SELECT section_nos FROM attempts WHERE id=%s", (attempt,))
    row = db.fetchone()
    assert row is not None
    for section_no in row["section_nos"]:
        for question in seeded.questions[section_no]:
            wrong = question not in correct
            tag = "distractor_trap" if question in seeded.choice_questions else "spelling"
            db.execute(
                """INSERT INTO answers(attempt_id,question_id,response,saved_at,is_correct,
                error_tags) VALUES (%s,%s,'{}',now(),%s,%s)""",
                (attempt, question, not wrong, [tag] if wrong else []),
            )
    assert update_progress(db, attempt)


def _get(client: TestClient, user: UUID) -> list[dict[str, Any]]:
    response = client.get(PATH, headers=as_user(user))
    assert response.status_code == 200, response.text
    return cast(list[dict[str, Any]], response.json())


def test_recommendations_need_a_signed_in_user(client: TestClient) -> None:
    assert client.get(PATH).status_code == 401


def test_a_new_learner_gets_the_newest_sets_of_the_least_practiced_type(
    client: TestClient,
    tips: Callable[[TipWriter], None],
    make_user: Callable[[], UUID],
    published: Callable[..., SeededTest],
) -> None:
    older, newer = published(), published(matching=(2,))
    result = _get(client, make_user())
    assert [(UUID(item["test_id"]), item["section_no"]) for item in result] == [
        (newer.id, 1),
        (newer.id, 2),
        (newer.id, 3),
    ]
    assert result[1] == {
        "test_id": str(newer.id),
        "section_no": 2,
        "question_type": "form_completion",
        "question_types": ["form_completion", "matching"],
        "reason": "least_practiced",
        "tip": STATIC_TIPS[None],
    }
    assert older.id not in {UUID(item["test_id"]) for item in result}


def test_a_learner_weak_at_matching_gets_matching_sets(
    db: Cursor,
    client: TestClient,
    tips: Callable[[TipWriter], None],
    make_user: Callable[[], UUID],
    published: Callable[..., SeededTest],
) -> None:
    """The L-32 review question: does a learner who is weak at matching get matching sets?"""
    user = make_user()
    llm = FakeLLMClient({"StudyTip": {"tip": TIP}})
    tips(TipWriter(llm, model="fake-explainer"))
    for _ in range(3):  # every form answer right, every matching answer wrong
        done = published(matching=(1, 2, 3, 4))
        right = {q for ids in done.questions.values() for q in ids} - done.choice_questions
        _answer_all(db, _attempt(db, user, done, [1, 2, 3, 4]), done, correct=right)
    practice = published(matching=(2, 4))  # form 24/24 (100 %), matching 0/12, mcq 0/0

    result = _get(client, user)
    assert [(UUID(item["test_id"]), item["section_no"]) for item in result] == [
        (practice.id, 2),
        (practice.id, 4),
    ]
    assert {item["reason"] for item in result} == {"weakest_type"}
    assert {item["question_type"] for item in result} == {"matching"}
    assert {item["tip"] for item in result} == {TIP}
    assert len(llm.calls) == 1
    assert llm.calls[0].user == (
        "Question type: matching\n"
        "Correct answers of this type: about 0%\n"
        "Most common mistake: distractor trap (a detail the speaker mentioned and then "
        "corrected or ruled out)"
    )
    assert _get(client, user) == result  # deterministic, and the tip comes from the cache
    assert len(llm.calls) == 1


def test_attempted_sections_are_never_recommended(
    db: Cursor,
    client: TestClient,
    tips: Callable[[TipWriter], None],
    make_user: Callable[[], UUID],
    published: Callable[..., SeededTest],
    make_test: Callable[..., SeededTest],
) -> None:
    user, other = make_user(), make_user()
    seeded = published()
    make_test(status="draft")  # never recommended
    _attempt(db, user, seeded, [1])
    _attempt(db, user, seeded, [3], status="in_progress")
    _attempt(db, other, seeded, [1, 2, 3, 4])  # another learner's attempt changes nothing
    assert [item["section_no"] for item in _get(client, user)] == [2, 4]
    assert [item["section_no"] for item in _get(client, other)] == []


def test_all_sets_done_gives_an_empty_list_without_an_llm_call(
    db: Cursor,
    client: TestClient,
    tips: Callable[[TipWriter], None],
    make_user: Callable[[], UUID],
    published: Callable[..., SeededTest],
) -> None:
    llm = FakeLLMClient({"StudyTip": {"tip": TIP}})
    tips(TipWriter(llm, model="fake-explainer"))
    user = make_user()
    assert _get(client, user) == []  # no published test at all
    seeded = published(sections=2)
    _attempt(db, user, seeded, [1, 2])
    assert _get(client, user) == []
    assert llm.calls == []


def test_an_llm_failure_gives_the_static_tip_of_the_top_error_tag(
    db: Cursor,
    client: TestClient,
    tips: Callable[[TipWriter], None],
    make_user: Callable[[], UUID],
    published: Callable[..., SeededTest],
) -> None:
    def fail(call: FakeCall) -> dict[str, str]:
        raise RuntimeError("provider down")

    tips(TipWriter(FakeLLMClient({"StudyTip": fail}), model="fake-explainer"))
    user = make_user()
    first, second = published(), published()
    for seeded in (first, second):  # 16 form answers, all wrong: spelling
        _answer_all(db, _attempt(db, user, seeded, [1, 2, 3, 4]), seeded, correct=set())
    newest = published()
    result = _get(client, user)
    assert [(item["question_type"], item["reason"]) for item in result] == [
        ("form_completion", "weakest_type")
    ] * 3
    assert {item["tip"] for item in result} == {STATIC_TIPS[ErrorTag.SPELLING]}
    assert {UUID(item["test_id"]) for item in result} == {newest.id}
    assert_no_private_data(result, newest.private_values)


def _seed_published_reading(db: Cursor, *, offset_mins: int) -> SeededTest:
    db.execute(
        """INSERT INTO tests (title, status, module, exam_type, blueprint, created_at)
        VALUES (%s, 'published', 'reading', 'academic', '{}',
                now() + make_interval(mins => %s)) RETURNING id""",
        (f"Reading Rec {uuid4().hex[:6]}", offset_mins),
    )
    row = db.fetchone()
    assert row is not None
    seeded = SeededTest(UUID(str(row["id"])))
    number = 0
    for section_no in (1, 2, 3):
        texts = [{"heading": None, "paragraphs": [{"label": "A", "text": "Passage text."}]}]
        db.execute(
            """INSERT INTO passages (exam_type, section_no, title, topic, texts, word_count,
            difficulty, status)
            VALUES ('academic', %s, %s, 'science', %s, 750, 3, 'approved') RETURNING id""",
            (section_no, f"Passage {section_no}", json.dumps(texts)),
        )
        passage = db.fetchone()
        assert passage is not None
        db.execute(
            """INSERT INTO sections (test_id, section_no, passage_id, instructions)
            VALUES (%s, %s, %s, %s) RETURNING id""",
            (seeded.id, section_no, passage["id"], f"Passage {section_no}"),
        )
        section = db.fetchone()
        assert section is not None
        groups = [
            ("sentence_completion", {"max_words": 2, "allow_number": True}, None, 4),
            ("mcq_single", None, [{"key": k, "text": f"Option {k}"} for k in "ABC"], 1),
        ]
        ids: list[UUID] = []
        for pos, (kind, wl, opts, cnt) in enumerate(groups, start=1):
            db.execute(
                """INSERT INTO question_groups (section_id, position, type, instructions,
                word_limit, options, allow_reuse)
                VALUES (%s, %s, %s, 'Answer.', %s, %s, false) RETURNING id""",
                (
                    section["id"],
                    pos,
                    kind,
                    None if wl is None else json.dumps(wl),
                    None if opts is None else json.dumps(opts),
                ),
            )
            group = db.fetchone()
            assert group is not None
            for _ in range(cnt):
                number += 1
                db.execute(
                    """INSERT INTO questions (test_id, group_id, number, prompt, correct_answer,
                    accepted_answers, evidence, difficulty, status, prompt_versions)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, 3, 'approved', '{}') RETURNING id""",
                    (
                        seeded.id,
                        group["id"],
                        number,
                        json.dumps({"label": f"Q{number}"}),
                        json.dumps("B" if opts else "word"),
                        json.dumps([] if opts else ["word"]),
                        json.dumps(
                            {
                                "paragraph": "A",
                                "start_char": 0,
                                "end_char": 7,
                                "quote": "Passage",
                                "role": "supports",
                            }
                        ),
                    ),
                )
                q = db.fetchone()
                assert q is not None
                qid = UUID(str(q["id"]))
                ids.append(qid)
                if opts:
                    seeded.choice_questions.add(qid)
        seeded.questions[section_no] = ids
    return seeded


def test_first_reading_tip_uses_the_passage_without_an_llm(
    db: Cursor,
    client: TestClient,
    tips: Callable[[TipWriter], None],
    make_user: Callable[[], UUID],
) -> None:
    unseen = _seed_published_reading(db, offset_mins=10)
    response = client.get(f"{PATH}?module=reading", headers=as_user(make_user()))
    assert response.status_code == 200
    items = response.json()
    assert {item["test_id"] for item in items} == {str(unseen.id)}
    assert {item["reason"] for item in items} == {"least_practiced"}
    assert {item["tip"] for item in items} == {
        "Underline the key words in each question. Look for the same idea in the passage, "
        "even when the wording changes."
    }


def test_recommendations_are_isolated_by_module(
    db: Cursor,
    client: TestClient,
    tips: Callable[[TipWriter], None],
    make_user: Callable[[], UUID],
    published: Callable[..., SeededTest],
) -> None:
    user = make_user()
    headers = as_user(user)

    listening_test = published()
    reading_done = _seed_published_reading(db, offset_mins=10)
    reading_open = _seed_published_reading(db, offset_mins=20)

    # Make the learner weak at sentence_completion in Reading (>=10 wrong answers).
    _answer_all(
        db,
        _attempt(db, user, reading_done, [1, 2, 3]),
        reading_done,
        correct=reading_done.choice_questions,
    )

    reading_recs = client.get(f"{PATH}?module=reading", headers=headers)
    assert reading_recs.status_code == 200
    r_items = reading_recs.json()
    assert [(UUID(i["test_id"]), i["section_no"]) for i in r_items] == [
        (reading_open.id, 1),
        (reading_open.id, 2),
        (reading_open.id, 3),
    ]
    assert {i["question_type"] for i in r_items} == {"sentence_completion"}
    assert {i["reason"] for i in r_items} == {"weakest_type"}
    assert str(listening_test.id) not in {i["test_id"] for i in r_items}

    listening_recs = client.get(f"{PATH}?module=listening", headers=headers)
    assert listening_recs.status_code == 200
    l_items = listening_recs.json()
    assert {UUID(i["test_id"]) for i in l_items} == {listening_test.id}
    assert str(reading_open.id) not in {i["test_id"] for i in l_items}

    bad = client.get(f"{PATH}?module=writing", headers=headers)
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "invalid_request"


def test_a_shared_question_type_stays_in_its_module(
    db: Cursor,
    client: TestClient,
    tips: Callable[[TipWriter], None],
    make_user: Callable[[], UUID],
    published: Callable[..., SeededTest],
) -> None:
    """Both modules use mcq_single, so only the module filters keep the results apart."""
    user = make_user()
    first, newest = published(), published()  # Listening, newer than every Reading test
    reading_open = _seed_published_reading(db, offset_mins=-10)
    for _ in range(4):  # Reading only: mcq_single 0/12, sentence_completion all right
        done = _seed_published_reading(db, offset_mins=-20)
        right = {q for ids in done.questions.values() for q in ids} - done.choice_questions
        _answer_all(db, _attempt(db, user, done, [1, 2, 3]), done, correct=right)

    reading = client.get(f"{PATH}?module=reading", headers=as_user(user)).json()
    assert {(i["test_id"], i["question_type"]) for i in reading} == {
        (str(reading_open.id), "mcq_single")
    }
    assert {i["tip"] for i in reading} == {READING_TIPS[ErrorTag.DISTRACTOR_TRAP]}

    # Reading answers do not count as Listening practice.
    assert {(i["question_type"], i["reason"]) for i in _get(client, user)} == {
        ("form_completion", "least_practiced")
    }

    # Listening now picks mcq_single too, but without the Reading error tags.
    everything = {q for ids in first.questions.values() for q in ids}
    _answer_all(db, _attempt(db, user, first, [1, 2, 3, 4]), first, correct=everything)
    listening = _get(client, user)
    assert {(i["test_id"], i["question_type"]) for i in listening} == {
        (str(newest.id), "mcq_single")
    }
    assert {i["tip"] for i in listening} == {STATIC_TIPS[None]}
