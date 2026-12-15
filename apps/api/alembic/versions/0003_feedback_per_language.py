"""One feedback row per answer and language (MASTER_CONTEXT §5, §11).

``GET /attempts/{id}/feedback?lang=`` serves English and Bangla explanations of the same
answer, so ``feedback`` is unique per ``(answer_id, lang)`` instead of per ``answer_id``.
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("feedback_answer_id_key", "feedback", type_="unique")
    op.create_unique_constraint("feedback_answer_id_lang_key", "feedback", ["answer_id", "lang"])


def downgrade() -> None:
    # Keep one row per answer: the default language's, else any, so the old key fits again.
    op.execute(
        """DELETE FROM feedback f USING feedback keep
        WHERE f.answer_id = keep.answer_id AND f.id <> keep.id
        AND (keep.lang = 'en', keep.id) > (f.lang = 'en', f.id)"""
    )
    op.drop_constraint("feedback_answer_id_lang_key", "feedback", type_="unique")
    op.create_unique_constraint("feedback_answer_id_key", "feedback", ["answer_id"])
