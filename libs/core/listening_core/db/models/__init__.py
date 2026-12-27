from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ARRAY,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from listening_core.db.base import Base, Created, Record, Updated
from listening_core.schemas.question_bank import QuestionType

question_type_enum = Enum(
    QuestionType,
    values_callable=lambda members: [item.value for item in members],
    name="question_type",
)


class User(Record, Updated, Created, Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("role IN ('learner','admin')"),)
    email: Mapped[str] = mapped_column(Text, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)


class Audio(Record, Updated, Created, Base):
    __tablename__ = "audios"
    __table_args__ = (
        CheckConstraint("source IN ('tts','real')"),
        CheckConstraint("qa_status IN ('pending','pass','fail')"),
    )
    storage_key: Mapped[str] = mapped_column(Text)
    duration_s: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(Text)
    speakers: Mapped[Any] = mapped_column(JSONB, nullable=False)
    loudness_lufs: Mapped[float | None] = mapped_column(Float)
    qa_status: Mapped[str] = mapped_column(Text)
    qa_report: Mapped[Any | None] = mapped_column(JSONB, nullable=True)


class Transcript(Record, Updated, Created, Base):
    __tablename__ = "transcripts"
    __table_args__ = (CheckConstraint("source IN ('script_aligned','asr')"),)
    audio_id: Mapped[UUID] = mapped_column(
        ForeignKey("audios.id", ondelete="RESTRICT"), unique=True
    )
    segments: Mapped[Any] = mapped_column(JSONB, nullable=False)
    source: Mapped[str] = mapped_column(Text)


class ListeningTest(Record, Updated, Created, Base):
    __tablename__ = "tests"
    __table_args__ = (
        CheckConstraint("status IN ('draft','published')"),
        CheckConstraint("module IN ('listening','reading')", name="ck_tests_module"),
        CheckConstraint(
            "exam_type IS NULL OR exam_type IN ('academic','general')",
            name="ck_tests_exam_type",
        ),
        CheckConstraint(
            "(module = 'reading' AND exam_type IS NOT NULL) "
            "OR (module = 'listening' AND exam_type IS NULL)",
            name="ck_tests_module_exam_type",
        ),
    )
    title: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    blueprint: Mapped[Any] = mapped_column(JSONB, nullable=False)
    module: Mapped[str] = mapped_column(Text, server_default="listening")
    exam_type: Mapped[str | None] = mapped_column(Text, nullable=True)


class Passage(Record, Updated, Created, Base):
    __tablename__ = "passages"
    __table_args__ = (
        CheckConstraint("exam_type IN ('academic','general')"),
        CheckConstraint("section_no BETWEEN 1 AND 3"),
        CheckConstraint("difficulty BETWEEN 1 AND 5"),
        CheckConstraint("status IN ('draft','validated','approved','rejected')"),
    )
    exam_type: Mapped[str] = mapped_column(Text)
    section_no: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text)
    topic: Mapped[str] = mapped_column(Text)
    texts: Mapped[Any] = mapped_column(JSONB, nullable=False)
    word_count: Mapped[int] = mapped_column(Integer)
    difficulty: Mapped[int] = mapped_column(Integer)
    glossary: Mapped[Any | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(Text)


class Section(Record, Updated, Created, Base):
    __tablename__ = "sections"
    __table_args__ = (
        CheckConstraint("section_no BETWEEN 1 AND 4"),
        CheckConstraint(
            "NOT (audio_id IS NOT NULL AND passage_id IS NOT NULL)",
            name="ck_sections_single_content_source",
        ),
        UniqueConstraint("test_id", "section_no"),
        UniqueConstraint("id", "test_id"),
    )
    test_id: Mapped[UUID] = mapped_column(ForeignKey("tests.id", ondelete="CASCADE"))
    section_no: Mapped[int] = mapped_column(Integer)
    audio_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("audios.id", ondelete="RESTRICT"), nullable=True
    )
    passage_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("passages.id", ondelete="RESTRICT"), nullable=True
    )
    instructions: Mapped[str] = mapped_column(Text)


class QuestionGroup(Record, Updated, Created, Base):
    __tablename__ = "question_groups"
    section_id: Mapped[UUID] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    type: Mapped[QuestionType] = mapped_column(question_type_enum)
    instructions: Mapped[str] = mapped_column(Text)
    word_limit: Mapped[Any | None] = mapped_column(JSONB, nullable=True)
    options: Mapped[Any | None] = mapped_column(JSONB, nullable=True)
    n_correct: Mapped[int | None] = mapped_column(Integer)
    allow_reuse: Mapped[bool] = mapped_column(Boolean)
    image_key: Mapped[str | None] = mapped_column(Text)
    template: Mapped[str | None] = mapped_column(Text)


class Question(Record, Updated, Created, Base):
    __tablename__ = "questions"
    __table_args__ = (
        CheckConstraint("number BETWEEN 1 AND 40"),
        CheckConstraint("difficulty BETWEEN 1 AND 5"),
        CheckConstraint("status IN ('draft','validated','approved','rejected')"),
        UniqueConstraint("test_id", "number"),
        Index("ix_questions_status", "status"),
    )
    test_id: Mapped[UUID] = mapped_column(ForeignKey("tests.id", ondelete="CASCADE"))
    group_id: Mapped[UUID] = mapped_column(ForeignKey("question_groups.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)
    prompt: Mapped[Any] = mapped_column(JSONB, nullable=False)
    correct_answer: Mapped[Any] = mapped_column(JSONB, nullable=False)
    accepted_answers: Mapped[Any] = mapped_column(JSONB, nullable=False)
    evidence: Mapped[Any] = mapped_column(JSONB, nullable=False)
    distractor_note: Mapped[str | None] = mapped_column(Text)
    difficulty: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text)
    validation: Mapped[Any | None] = mapped_column(JSONB, nullable=True)
    prompt_versions: Mapped[Any] = mapped_column(JSONB, nullable=False)
    reject_reason: Mapped[str | None] = mapped_column(Text)


class GenerationRun(Record, Updated, Created, Base):
    __tablename__ = "generation_runs"
    __table_args__ = (
        CheckConstraint("module IN ('listening','reading')", name="ck_generation_runs_module"),
    )
    section_no: Mapped[int] = mapped_column(Integer)
    topic: Mapped[str] = mapped_column(Text)
    state: Mapped[Any] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(Text)
    retries: Mapped[int] = mapped_column(Integer)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric)
    test_id: Mapped[UUID | None] = mapped_column(ForeignKey("tests.id", ondelete="SET NULL"))
    module: Mapped[str] = mapped_column(Text, server_default="listening")


class Attempt(Record, Updated, Created, Base):
    __tablename__ = "attempts"
    __table_args__ = (
        CheckConstraint("mode IN ('exam','practice')"),
        CheckConstraint("status IN ('in_progress','submitted')"),
        Index("ix_attempts_user_id_status", "user_id", "status"),
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    test_id: Mapped[UUID] = mapped_column(ForeignKey("tests.id", ondelete="RESTRICT"))
    mode: Mapped[str] = mapped_column(Text)
    section_nos: Mapped[list[int]] = mapped_column(ARRAY(Integer))
    status: Mapped[str] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    raw_score: Mapped[int | None] = mapped_column(Integer)
    band_estimate: Mapped[Decimal | None] = mapped_column(Numeric)
    section_scores: Mapped[Any | None] = mapped_column(JSONB, nullable=True)
    current_section: Mapped[int | None] = mapped_column(Integer)


class AttemptSection(Record, Updated, Created, Base):
    __tablename__ = "attempt_sections"
    __table_args__ = (UniqueConstraint("attempt_id", "section_no"),)
    attempt_id: Mapped[UUID] = mapped_column(ForeignKey("attempts.id", ondelete="CASCADE"))
    section_no: Mapped[int] = mapped_column(Integer)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    audio_play_count: Mapped[int] = mapped_column(Integer, server_default="0")
    last_audio_url_issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Answer(Record, Updated, Created, Base):
    __tablename__ = "answers"
    __table_args__ = (
        UniqueConstraint("attempt_id", "question_id"),
        Index("ix_answers_attempt_id", "attempt_id"),
    )
    attempt_id: Mapped[UUID] = mapped_column(ForeignKey("attempts.id", ondelete="CASCADE"))
    question_id: Mapped[UUID] = mapped_column(ForeignKey("questions.id", ondelete="RESTRICT"))
    response: Mapped[Any] = mapped_column(JSONB, nullable=False)
    saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    is_correct: Mapped[bool | None] = mapped_column(Boolean)
    reason_code: Mapped[str | None] = mapped_column(Text)
    error_tags: Mapped[list[str] | None] = mapped_column(ARRAY(Text))


class Feedback(Record, Updated, Created, Base):
    __tablename__ = "feedback"
    __table_args__ = (
        CheckConstraint("status IN ('pending','ready','failed')"),
        UniqueConstraint("answer_id", "lang"),  # one row per answer and language (§11)
    )
    answer_id: Mapped[UUID] = mapped_column(ForeignKey("answers.id", ondelete="CASCADE"))
    explanation: Mapped[Any | None] = mapped_column(JSONB, nullable=True)
    lang: Mapped[str] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    prompt_version: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)


class UserTypeStats(Record, Updated, Created, Base):
    __tablename__ = "user_type_stats"
    __table_args__ = (
        CheckConstraint("module IN ('listening','reading')", name="ck_user_type_stats_module"),
        UniqueConstraint("user_id", "question_type", "module"),
        Index("ix_user_type_stats_user_id", "user_id"),
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    question_type: Mapped[QuestionType] = mapped_column(question_type_enum)
    attempted: Mapped[int] = mapped_column(Integer)
    correct: Mapped[int] = mapped_column(Integer)
    module: Mapped[str] = mapped_column(Text, server_default="listening")


class UserErrorStats(Record, Updated, Created, Base):
    __tablename__ = "user_error_stats"
    __table_args__ = (
        CheckConstraint("module IN ('listening','reading')", name="ck_user_error_stats_module"),
        UniqueConstraint("user_id", "error_tag", "module"),
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    error_tag: Mapped[str] = mapped_column(Text)
    count: Mapped[int] = mapped_column(Integer)
    module: Mapped[str] = mapped_column(Text, server_default="listening")


class ProcessedAttempt(Created, Base):
    __tablename__ = "progress_processed_attempts"
    attempt_id: Mapped[UUID] = mapped_column(
        ForeignKey("attempts.id", ondelete="CASCADE"), primary_key=True
    )


class LLMCache(Created, Base):
    __tablename__ = "llm_cache"
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    response: Mapped[Any] = mapped_column(JSONB, nullable=False)
    model: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LLMDailySpend(Created, Updated, Base):
    __tablename__ = "llm_daily_spend"
    day: Mapped[date] = mapped_column(primary_key=True)
    usd: Mapped[Decimal] = mapped_column(Numeric)
