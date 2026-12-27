"""Feedback job and feedback reads (MASTER_CONTEXT §5, §7, §11; L-29).

A job explains one attempt in one language. ``feedback`` holds one row per answer and
language. After ``POST /attempts/{id}/submit`` commits, the submit route calls
``BackgroundFeedbackQueue.enqueue`` for the default language (``FEEDBACK_DEFAULT_LANG``)
through FastAPI ``BackgroundTasks``; the first ``GET /attempts/{id}/feedback?lang=`` in another
language starts that language's job. ``enqueue`` only hands the job to ``FeedbackJobs``, a
small thread pool of its own, so slow LLM calls never hold the threads that serve requests.
``FeedbackWorker.process`` then:

1. claims the attempt's wrong and blank answers in its language: their ``feedback`` rows
   become ``pending`` with ``updated_at`` = now, a lease (one commit);
2. explains each answer (LLM, or the fallback template) with no transaction open;
3. stores each explanation as ``ready`` in its own commit, so polling shows progress, and
   renews the lease on the answers it has still to do.

A ``pending`` row whose lease is older than ``STALE_AFTER`` belongs to a job that died
(server restart, database error). Only such rows, ``failed`` rows and new rows can be
claimed, so two jobs, even in different API processes, never explain the same answer at the
same time. ``read_feedback`` reports answers that no live job owns, and the route then runs
the job. An answer whose stored data cannot be read gets ``unavailable_explanation`` and is
stored as ``failed``, so every finished answer has text; ``ready`` rows are never redone.
When the API stops, queued jobs are dropped and a running job stops after its current answer
(``stop_feedback_jobs``); the leases bring the rest back on the next poll.
"""

import logging
import os
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Event, Lock
from typing import Any, Protocol
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from app.deps import Cursor
from app.errors import ApiError, ErrorCode
from app.schemas.http import Feedback, FeedbackItem
from app.services.feedback.explainer import (
    UNAVAILABLE_VERSION,
    ExplainContext,
    Explainer,
    ExplainResult,
    Lang,
    ReadingContext,
    ReadingResult,
    passage_window,
    unavailable_explanation,
    unavailable_reading_explanation,
)
from app.services.feedback.tagging import tag_answers
from app.services.sessions import owned_attempt
from listening_core.config import load_llm_settings
from listening_core.llm.cache import ResultCache
from listening_core.llm.client import StructuredLLM, create_llm_client
from listening_core.schemas.grading import ReasonCode
from listening_core.schemas.question_bank import (
    Evidence,
    Option,
    QuestionType,
    TextEvidence,
    WordLimit,
    is_text_answer,
)
from listening_core.schemas.transcript import Transcript

logger = logging.getLogger("app.feedback")

Transaction = Callable[[], AbstractContextManager[Cursor]]

FEEDBACK_THREADS = 2  # concurrent feedback jobs per API process
# Lease on a pending answer. A live job renews it after every answer, and one answer takes
# at most about 3 minutes (two provider calls, each 30 s timeout + one retry after <= 30 s).
STALE_AFTER = timedelta(minutes=10)
_FINISHED = ("ready", "failed")

_WRONG_ANSWERS = """SELECT a.id AS answer_id,a.question_id,a.response,a.reason_code,a.error_tags,
q.prompt,q.correct_answer,q.accepted_answers,q.evidence,q.distractor_note,
g.type,g.instructions,g.word_limit,g.options,s.audio_id,f.status AS feedback_status,
e.module,p.texts AS passage_texts,
(SELECT jsonb_agg(o.correct_answer ORDER BY o.number) FROM questions o WHERE o.group_id=g.id)
AS group_keys,
(SELECT jsonb_agg(oa.response) FROM answers oa JOIN questions o ON o.id=oa.question_id
WHERE oa.attempt_id=a.attempt_id AND o.group_id=g.id) AS group_responses
FROM attempts t JOIN answers a ON a.attempt_id=t.id JOIN questions q ON q.id=a.question_id
JOIN question_groups g ON g.id=q.group_id JOIN sections s ON s.id=g.section_id
JOIN tests e ON e.id=t.test_id LEFT JOIN passages p ON p.id=s.passage_id
LEFT JOIN feedback f ON f.answer_id=a.id AND f.lang=%(lang)s
WHERE t.id=%(attempt)s AND t.status='submitted' AND a.is_correct IS FALSE ORDER BY q.number"""


@contextmanager
def database_transaction() -> Iterator[Cursor]:
    """One transaction on its own connection, committed when the block ends without error."""
    url = os.environ["DATABASE_URL"]
    with psycopg.connect(url, row_factory=dict_row) as connection, connection.cursor() as cursor:
        yield cursor


def _utc_now() -> datetime:
    return datetime.now(UTC)


def default_lang(env: Mapping[str, str] | None = None) -> Lang:
    """``FEEDBACK_DEFAULT_LANG`` (§13): ``en`` (default) or ``bn``."""
    value = (os.environ if env is None else env).get("FEEDBACK_DEFAULT_LANG", "").strip().lower()
    if value == "bn":
        return "bn"
    if value not in ("", "en"):
        logger.warning("FEEDBACK_DEFAULT_LANG=%r is not en or bn; using en", value)
    return "en"


class FeedbackWorker:
    def __init__(
        self,
        explainer: Explainer,
        *,
        lang: Lang = "en",
        transaction: Transaction = database_transaction,
        now: Callable[[], datetime] = _utc_now,
        tagger: Callable[[UUID], Any] | None = None,
    ) -> None:
        self.explainer = explainer
        self.lang = lang
        self.transaction = transaction
        self.now = now
        self.tagger = tagger

    def process(self, attempt_id: UUID, stop: Callable[[], bool] = lambda: False) -> int:
        """Tag wrong answers (when ``tagger`` is set) and explain those that no live job owns.

        ``stop`` is checked before each answer; answers left when it is true keep their
        lease and are picked up again once it expires. Returns how many answers were claimed.
        """
        if self.tagger is not None:
            try:
                self.tagger(attempt_id)
            except Exception as exc:  # tagging failure must never block explanations
                logger.warning(
                    "feedback tagging failed attempt=%s error=%s", attempt_id, type(exc).__name__
                )
        with self.transaction() as db:
            db.execute(_WRONG_ANSWERS, {"attempt": attempt_id, "lang": self.lang})
            rows = [row for row in db.fetchall() if row["feedback_status"] != "ready"]
            if not rows:
                return 0
            now = self.now()
            db.execute(
                """INSERT INTO feedback(answer_id,lang,status,updated_at)
                SELECT unnest(%(ids)s::uuid[]),%(lang)s,'pending',%(now)s
                ON CONFLICT (answer_id,lang) DO UPDATE SET status='pending',updated_at=%(now)s
                WHERE feedback.status='failed'
                OR (feedback.status='pending' AND feedback.updated_at<%(expired)s)
                RETURNING answer_id""",
                {
                    "ids": [row["answer_id"] for row in rows],
                    "lang": self.lang,
                    "now": now,
                    "expired": now - STALE_AFTER,
                },
            )
            claimed = {row["answer_id"] for row in db.fetchall()}
            rows = [row for row in rows if row["answer_id"] in claimed]
            transcripts = _load_transcripts(
                db, {row["audio_id"] for row in rows if row["audio_id"] is not None}
            )
        for index, row in enumerate(rows):
            if stop():
                logger.info(
                    "feedback job stopped attempt=%s left=%d", attempt_id, len(rows) - index
                )
                break
            later = [other["answer_id"] for other in rows[index + 1 :]]
            self._explain_one(row, transcripts.get(row["audio_id"]), later)
        return len(rows)

    def _explain_one(
        self, row: Mapping[str, Any], transcript: Transcript | None, later: list[UUID]
    ) -> None:
        status = "ready"
        is_reading = row["module"] == "reading"
        result: ExplainResult | ReadingResult
        try:
            if is_reading:
                result = self.explainer.explain_reading(build_reading_context(row), self.lang)
            else:
                result = self.explainer.explain(build_context(row, transcript), self.lang)
        except Exception as exc:  # bad stored data must not stop the other answers
            logger.warning(
                "feedback failed answer=%s error=%s", row["answer_id"], type(exc).__name__
            )
            status = "failed"
            reason, tags = _reason(row["reason_code"]), row["error_tags"] or ()
            if is_reading:
                result = ReadingResult(
                    unavailable_reading_explanation(reason, tags),
                    "en",
                    None,
                    UNAVAILABLE_VERSION,
                    "unreadable",
                )
            else:
                explanation = unavailable_explanation(reason, tags)
                result = ExplainResult(explanation, "en", None, UNAVAILABLE_VERSION, "unreadable")
        self._save(row["answer_id"], status, result, later)

    def _save(
        self,
        answer_id: UUID,
        status: str,
        result: ExplainResult | ReadingResult,
        later: list[UUID],
    ) -> None:
        """Store one answer of this job's language and renew the lease on the answers the job
        has still to do. A row another job already finished, after this job's lease expired,
        is left as it is. ``lang`` stays the requested language: the fallback templates are
        English, and they still answer a Bangla request."""
        now = self.now()
        try:
            with self.transaction() as db:
                db.execute(
                    """UPDATE feedback SET explanation=%s::jsonb,model=%s,prompt_version=%s,
                    status=%s,updated_at=%s
                    WHERE answer_id=%s AND lang=%s AND status<>'ready'""",
                    (
                        result.explanation.model_dump_json(),
                        result.model,
                        result.prompt_version,
                        status,
                        now,
                        answer_id,
                        self.lang,
                    ),
                )
                if later:
                    db.execute(
                        """UPDATE feedback SET updated_at=%s
                        WHERE answer_id=ANY(%s) AND lang=%s AND status='pending'""",
                        (now, later, self.lang),
                    )
        except Exception as exc:  # the row stays pending; its lease expires and a poll reruns
            logger.warning("feedback not saved answer=%s error=%s", answer_id, type(exc).__name__)


def build_context(row: Mapping[str, Any], transcript: Transcript | None) -> ExplainContext:
    """Turn one ``_WRONG_ANSWERS`` row into the explainer's input."""
    return ExplainContext(
        **_answer_fields(row),
        evidence=Evidence.model_validate(row["evidence"]),
        transcript=transcript,
    )


def build_reading_context(row: Mapping[str, Any]) -> ReadingContext:
    """The same for a Reading answer: text evidence and the paragraphs around it."""
    evidence = TextEvidence.model_validate(row["evidence"])
    return ReadingContext(
        **_answer_fields(row),
        evidence=evidence,
        paragraphs=passage_window(row["passage_texts"], evidence.paragraph),
    )


def _answer_fields(row: Mapping[str, Any]) -> dict[str, Any]:
    question_type = QuestionType(row["type"])
    if is_text_answer(question_type):
        correct: tuple[str, ...] = (str(row["correct_answer"]),)
    elif question_type == QuestionType.MCQ_MULTI:
        keys = (key for value in row["group_keys"] or () for key in _keys(value))
        correct = tuple(dict.fromkeys(keys))
    else:
        correct = _keys(row["correct_answer"])
    choices = (_response_value(value) for value in row.get("group_responses") or ())
    word_limit = row["word_limit"]
    return {
        "question_id": row["question_id"],
        "question_type": question_type,
        "prompt": row["prompt"] or {},
        "instructions": row["instructions"],
        "word_limit": None if word_limit is None else WordLimit.model_validate(word_limit),
        "options": tuple(Option.model_validate(option) for option in row["options"] or ()),
        "response": _response_value(row["response"]),
        "correct_answers": correct,
        "accepted_answers": tuple(str(answer) for answer in row["accepted_answers"] or ()),
        "distractor_note": row["distractor_note"],
        "reason_code": _reason(row["reason_code"]),
        "stored_tags": tuple(row["error_tags"] or ()),
        "group_choices": tuple(
            dict.fromkeys(c.strip().upper() for c in choices if c and c.strip())
        ),
    }


def _keys(value: Any) -> tuple[str, ...]:
    return tuple(str(key) for key in value) if isinstance(value, list) else (str(value),)


def _response_value(response: Any) -> str | None:
    if isinstance(response, dict):
        value = response.get("text", response.get("choice"))
        return value if isinstance(value, str) else None
    return None


def _reason(code: str | None) -> ReasonCode:
    """The stored reason code; anything unknown (or ``correct`` on a wrong row) is ``wrong``."""
    if code is None or code not in ReasonCode or code == ReasonCode.CORRECT:
        return ReasonCode.WRONG
    return ReasonCode(code)


def _load_transcripts(db: Cursor, audio_ids: set[UUID]) -> dict[UUID, Transcript]:
    db.execute(
        "SELECT audio_id,source,segments FROM transcripts WHERE audio_id=ANY(%s)",
        (list(audio_ids),),
    )
    transcripts: dict[UUID, Transcript] = {}
    for row in db.fetchall():
        try:
            transcripts[row["audio_id"]] = Transcript.model_validate(row)
        except ValueError:
            logger.warning("transcript unreadable audio=%s; using the fallback", row["audio_id"])
    return transcripts


# --------------------------------------------------------------------------- queue


def default_worker(lang: Lang) -> FeedbackWorker:
    """A worker for one job in ``lang``, from env (``LLM_*``). Without a usable LLM
    configuration every answer gets the fallback template.

    Built per job, not kept for the life of the process: ``LLMClient`` keeps a usage record
    for every call it makes. Budget and cache state live in the database, so nothing is lost.
    """
    settings = load_llm_settings()
    llm: StructuredLLM | None = None
    if settings.provider and settings.model_explainer:
        try:
            llm = create_llm_client(settings)
        except Exception as exc:  # a broken LLM setup must not break feedback
            logger.warning("feedback LLM disabled: %s: %s", type(exc).__name__, exc)
    explainer = Explainer(llm, model=settings.model_explainer, cache=ResultCache())
    return FeedbackWorker(
        explainer,
        lang=lang,
        tagger=lambda attempt_id: tag_answers(attempt_id, llm=llm, model=settings.model_explainer),
    )


JobKey = tuple[UUID, Lang]  # one job per attempt and language


class JobRunner(Protocol):
    def submit(self, key: JobKey, job: Callable[[], None]) -> bool: ...

    def stopping(self) -> bool: ...


class FeedbackJobs:
    """Feedback jobs of this process: a small thread pool, one job per attempt and language
    at a time.

    The pool is separate from the threads that serve requests, so many slow jobs cannot
    starve autosave or other routes.
    """

    def __init__(self, threads: int = FEEDBACK_THREADS) -> None:
        self._executor = ThreadPoolExecutor(max_workers=threads, thread_name_prefix="feedback")
        self._active: set[JobKey] = set()
        self._lock = Lock()
        self._stopping = Event()

    def submit(self, key: JobKey, job: Callable[[], None]) -> bool:
        """Start ``job`` unless this attempt and language already has one queued or running."""
        with self._lock:
            if key in self._active:
                return False
            self._active.add(key)

        def run() -> None:
            try:
                job()
            finally:
                with self._lock:
                    self._active.discard(key)

        try:
            self._executor.submit(run)
        except RuntimeError:  # the pool is shutting down with the process
            with self._lock:
                self._active.discard(key)
            raise
        return True

    def stopping(self) -> bool:
        """True once ``close`` has been called: running jobs stop after their current answer."""
        return self._stopping.is_set()

    def close(self, *, cancel: bool = False) -> None:
        """Stop taking jobs. ``cancel`` drops queued jobs and asks running ones to stop."""
        if cancel:
            self._stopping.set()
        self._executor.shutdown(wait=True, cancel_futures=cancel)


class _ProcessJobs:
    """The process's one feedback pool. Created under a lock: two requests right after
    startup must not each build one (``functools.cache`` does not prevent that), or the
    second pool escapes the one-job-per-attempt check and the shutdown hook."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._jobs: FeedbackJobs | None = None

    def get(self) -> FeedbackJobs:
        with self._lock:
            if self._jobs is None:
                self._jobs = FeedbackJobs()
            return self._jobs

    def stop(self) -> None:
        with self._lock:
            jobs, self._jobs = self._jobs, None
        if jobs is not None:  # closed outside the lock: it waits for the running answers
            jobs.close(cancel=True)


_PROCESS_JOBS = _ProcessJobs()


def default_jobs() -> FeedbackJobs:
    return _PROCESS_JOBS.get()


def stop_feedback_jobs() -> None:
    """On API shutdown: drop queued jobs and wait only for the answer each running job is on
    (at most about 3 minutes, usually seconds), not for the whole backlog. A restarted app
    gets a new pool."""
    _PROCESS_JOBS.stop()


class BackgroundFeedbackQueue:
    """``FeedbackQueue`` used by the submit and feedback routes.

    The routes call ``background.add_task(queue.enqueue, attempt_id, lang)``. ``enqueue``
    returns at once: the job runs in ``FeedbackJobs``. A real job queue can replace this class
    later without changing the routes.
    """

    def __init__(
        self,
        worker: Callable[[Lang], FeedbackWorker] = default_worker,
        jobs: Callable[[], JobRunner] = default_jobs,
    ) -> None:
        self._worker = worker
        self._jobs = jobs

    def enqueue(self, attempt_id: UUID, lang: Lang) -> None:
        try:
            jobs = self._jobs()
            jobs.submit((attempt_id, lang), lambda: self._run(attempt_id, lang, jobs.stopping))
        except Exception as exc:  # never fail a request; a later poll runs the job again
            logger.warning(
                "feedback job not started attempt=%s error=%s", attempt_id, type(exc).__name__
            )

    def _run(self, attempt_id: UUID, lang: Lang, stop: Callable[[], bool]) -> None:
        try:
            self._worker(lang).process(attempt_id, stop)
        except Exception as exc:  # unprocessed rows stay pending; a later poll runs it again
            logger.warning(
                "feedback job failed attempt=%s error=%s", attempt_id, type(exc).__name__
            )


# --------------------------------------------------------------------------- read


@dataclass(frozen=True)
class FeedbackRead:
    feedback: Feedback
    stale: bool  # an unfinished answer has no live job: run this language's job


def read_feedback(
    db: Cursor, user_id: UUID, attempt_id: UUID, now: datetime, lang: Lang, *, submit_lang: Lang
) -> FeedbackRead:
    """Explanations in ``lang`` for the wrong and blank answers of the user's submitted attempt.

    ``status`` is ``pending`` while any of them has no finished row (``ready`` or ``failed``)
    with text; once ``ready``, every item has an explanation. An unfinished answer is
    ``stale`` when its lease expired, or when it has no row and no job was started for it:
    submit starts ``submit_lang``'s job, so in that language a missing row waits
    ``STALE_AFTER`` from submit like a lease.
    """
    attempt = owned_attempt(db, user_id, attempt_id)
    if attempt["status"] != "submitted":
        raise ApiError(409, ErrorCode.ATTEMPT_NOT_SUBMITTED)
    db.execute(
        """SELECT a.question_id,f.status,f.explanation,coalesce(f.updated_at,
        CASE WHEN %(submit_job)s THEN coalesce(t.submitted_at,t.updated_at) END) AS since
        FROM answers a JOIN attempts t ON t.id=a.attempt_id JOIN questions q ON q.id=a.question_id
        LEFT JOIN feedback f ON f.answer_id=a.id AND f.lang=%(lang)s
        WHERE a.attempt_id=%(attempt)s AND a.is_correct IS FALSE ORDER BY q.number""",
        {"attempt": attempt_id, "lang": lang, "submit_job": lang == submit_lang},
    )
    rows = db.fetchall()
    finished = [row["status"] in _FINISHED and row["explanation"] is not None for row in rows]
    waiting = [row for row, done in zip(rows, finished, strict=True) if not done]
    feedback = Feedback(
        status="pending" if waiting else "ready",
        items=[
            FeedbackItem(
                question_id=row["question_id"], explanation=row["explanation"] if done else None
            )
            for row, done in zip(rows, finished, strict=True)
        ],
    )
    expired = now - STALE_AFTER
    stale = any(row["since"] is None or row["since"] < expired for row in waiting)
    return FeedbackRead(feedback, stale)
