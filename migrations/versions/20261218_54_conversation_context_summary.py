"""Persist the incremental conversation summary and its committed cursor."""

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME
from alembic import op

revision = "20261218_54_context_summary"
down_revision = "20261215_53_turn_reply_route"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "nlp_conversation_context_summaries",
        sa.Column("conversation_id", sa.String(128, collation="ascii_bin"), sa.ForeignKey("nlp_conversations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("summary", sa.String(199), nullable=False),
        sa.Column("through_turn_id", sa.String(36, collation="ascii_bin"), nullable=False),
        sa.Column("through_created_at", DATETIME(fsp=6), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", DATETIME(fsp=6), nullable=False, server_default=sa.text("UTC_TIMESTAMP(6)")),
        comment="会话增量摘要及已压缩历史回合游标。",
    )


def downgrade() -> None:
    op.drop_table("nlp_conversation_context_summaries")
