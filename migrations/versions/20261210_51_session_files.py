"""Scope student sidebar files and folders to a conversation."""

from alembic import op
import sqlalchemy as sa


revision = "20261210_51_session_files"
down_revision = "20261209_50_tutoring_comments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("nlp_user_files", sa.Column("conversation_id", sa.String(128, collation="ascii_bin"), nullable=True))
    op.create_index("ix_nlp_user_files_conversation_id", "nlp_user_files", ["conversation_id"])
    op.create_foreign_key(
        "fk_nlp_user_files_conversation", "nlp_user_files", "nlp_conversations",
        ["conversation_id"], ["id"], ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint("fk_nlp_user_files_conversation", "nlp_user_files", type_="foreignkey")
    op.drop_index("ix_nlp_user_files_conversation_id", table_name="nlp_user_files")
    op.drop_column("nlp_user_files", "conversation_id")
