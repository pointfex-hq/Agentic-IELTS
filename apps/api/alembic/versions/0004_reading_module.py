"""Reading module schema: module, exam_type, passages, section links (MASTER_CONTEXT_READING §R4).

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_READING_QUESTION_TYPES: tuple[str, ...] = (
    "true_false_not_given",
    "yes_no_not_given",
    "matching_headings",
    "matching_information",
    "matching_features",
    "matching_sentence_endings",
    "summary_completion_bank",
    "diagram_label_completion",
)


def upgrade() -> None:
    for question_type in _READING_QUESTION_TYPES:
        op.execute(f"ALTER TYPE question_type ADD VALUE IF NOT EXISTS '{question_type}'")

    op.add_column(
        "tests",
        sa.Column("module", sa.Text(), server_default="listening", nullable=False),
    )
    op.add_column("tests", sa.Column("exam_type", sa.Text(), nullable=True))
    op.create_check_constraint("ck_tests_module", "tests", "module IN ('listening','reading')")
    op.create_check_constraint(
        "ck_tests_exam_type",
        "tests",
        "exam_type IS NULL OR exam_type IN ('academic','general')",
    )
    op.create_check_constraint(
        "ck_tests_module_exam_type",
        "tests",
        "(module = 'reading' AND exam_type IS NOT NULL) "
        "OR (module = 'listening' AND exam_type IS NULL)",
    )

    op.create_table(
        "passages",
        sa.Column("exam_type", sa.Text(), nullable=False),
        sa.Column("section_no", sa.Integer(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("topic", sa.Text(), nullable=False),
        sa.Column("texts", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("word_count", sa.Integer(), nullable=False),
        sa.Column("difficulty", sa.Integer(), nullable=False),
        sa.Column("glossary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("exam_type IN ('academic','general')"),
        sa.CheckConstraint("section_no BETWEEN 1 AND 3"),
        sa.CheckConstraint("difficulty BETWEEN 1 AND 5"),
        sa.CheckConstraint("status IN ('draft','validated','approved','rejected')"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.add_column("sections", sa.Column("passage_id", sa.Uuid(), nullable=True))
    op.alter_column("sections", "audio_id", existing_type=sa.Uuid(), nullable=True)
    op.create_foreign_key(
        "sections_passage_id_fkey",
        "sections",
        "passages",
        ["passage_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "ck_sections_single_content_source",
        "sections",
        "NOT (audio_id IS NOT NULL AND passage_id IS NOT NULL)",
    )

    op.add_column(
        "generation_runs",
        sa.Column("module", sa.Text(), server_default="listening", nullable=False),
    )
    op.create_check_constraint(
        "ck_generation_runs_module", "generation_runs", "module IN ('listening','reading')"
    )

    op.add_column(
        "user_type_stats",
        sa.Column("module", sa.Text(), server_default="listening", nullable=False),
    )
    op.create_check_constraint(
        "ck_user_type_stats_module", "user_type_stats", "module IN ('listening','reading')"
    )
    op.drop_constraint(
        "user_type_stats_user_id_question_type_key", "user_type_stats", type_="unique"
    )
    op.create_unique_constraint(
        "user_type_stats_user_id_question_type_module_key",
        "user_type_stats",
        ["user_id", "question_type", "module"],
    )

    op.add_column(
        "user_error_stats",
        sa.Column("module", sa.Text(), server_default="listening", nullable=False),
    )
    op.create_check_constraint(
        "ck_user_error_stats_module", "user_error_stats", "module IN ('listening','reading')"
    )
    op.drop_constraint("user_error_stats_user_id_error_tag_key", "user_error_stats", type_="unique")
    op.create_unique_constraint(
        "user_error_stats_user_id_error_tag_module_key",
        "user_error_stats",
        ["user_id", "error_tag", "module"],
    )


def downgrade() -> None:
    # Refuse destructive downgrade while any Reading rows exist so we never turn
    # Reading tests into 0-section Listening tests or silently drop Reading data.
    # PostgreSQL cannot remove enum values from `question_type` in place; the 8
    # added Reading values stay unused under 0003 and are dropped if 0001 is
    # downgraded to base.
    op.execute(
        """DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM tests WHERE module = 'reading')
               OR EXISTS (SELECT 1 FROM passages)
               OR EXISTS (
                   SELECT 1 FROM sections WHERE audio_id IS NULL OR passage_id IS NOT NULL
               )
               OR EXISTS (SELECT 1 FROM generation_runs WHERE module = 'reading')
               OR EXISTS (SELECT 1 FROM user_type_stats WHERE module = 'reading')
               OR EXISTS (SELECT 1 FROM user_error_stats WHERE module = 'reading')
            THEN
                RAISE EXCEPTION
                    'Cannot downgrade migration 0004 while Reading rows exist; '
                    'remove Reading data or restore a pre-0004 backup instead.';
            END IF;
        END $$;"""
    )

    op.drop_constraint(
        "user_error_stats_user_id_error_tag_module_key", "user_error_stats", type_="unique"
    )
    op.create_unique_constraint(
        "user_error_stats_user_id_error_tag_key", "user_error_stats", ["user_id", "error_tag"]
    )
    op.drop_constraint("ck_user_error_stats_module", "user_error_stats", type_="check")
    op.drop_column("user_error_stats", "module")

    op.drop_constraint(
        "user_type_stats_user_id_question_type_module_key", "user_type_stats", type_="unique"
    )
    op.create_unique_constraint(
        "user_type_stats_user_id_question_type_key",
        "user_type_stats",
        ["user_id", "question_type"],
    )
    op.drop_constraint("ck_user_type_stats_module", "user_type_stats", type_="check")
    op.drop_column("user_type_stats", "module")

    op.drop_constraint("ck_generation_runs_module", "generation_runs", type_="check")
    op.drop_column("generation_runs", "module")

    op.drop_constraint("ck_sections_single_content_source", "sections", type_="check")
    op.drop_constraint("sections_passage_id_fkey", "sections", type_="foreignkey")
    op.drop_column("sections", "passage_id")
    op.alter_column("sections", "audio_id", existing_type=sa.Uuid(), nullable=False)

    op.drop_table("passages")

    op.drop_constraint("ck_tests_module_exam_type", "tests", type_="check")
    op.drop_constraint("ck_tests_exam_type", "tests", type_="check")
    op.drop_constraint("ck_tests_module", "tests", type_="check")
    op.drop_column("tests", "exam_type")
    op.drop_column("tests", "module")
