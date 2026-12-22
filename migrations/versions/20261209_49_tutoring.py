"""Add one-to-one tutoring pairs, assignments, and messages."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME

revision = "20261209_49_tutoring"
down_revision = "20261001_48_account_delete_self"
branch_labels = None
depends_on = None


def upgrade() -> None:
    uuid = sa.String(36, collation="ascii_bin")

    def created_at():
        return sa.Column("created_at", DATETIME(fsp=6), nullable=False, server_default=sa.text("(utc_timestamp(6))"))

    op.create_table(
        "nlp_tutoring_pairs",
        sa.Column("id", uuid, primary_key=True),
        sa.Column("workspace_id", uuid, sa.ForeignKey("nlp_workspaces.id"), nullable=False),
        sa.Column("teacher_id", uuid, sa.ForeignKey("nlp_users.id"), nullable=False),
        sa.Column("student_id", uuid, sa.ForeignKey("nlp_users.id"), nullable=False),
        sa.Column("active_slot", sa.Integer()),
        sa.Column("archived_at", DATETIME(fsp=6)),
        sa.Column("teacher_seen", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("student_seen", sa.Integer(), nullable=False, server_default="0"),
        created_at(),
        sa.UniqueConstraint("workspace_id", "teacher_id", "active_slot", name="uq_tutoring_active_teacher"),
        sa.UniqueConstraint("workspace_id", "student_id", "active_slot", name="uq_tutoring_active_student"),
        sa.CheckConstraint("teacher_id <> student_id", name="distinct_accounts"),
        sa.CheckConstraint(
            "(archived_at IS NULL AND active_slot IS NOT NULL AND active_slot = 1) OR "
            "(archived_at IS NOT NULL AND active_slot IS NULL)", name="active_slot",
        ),
    )
    op.create_index("ix_tutoring_pair_teacher", "nlp_tutoring_pairs", ["teacher_id", "archived_at"])
    op.create_index("ix_tutoring_pair_student", "nlp_tutoring_pairs", ["student_id", "archived_at"])
    op.create_table(
        "nlp_tutoring_assignments",
        sa.Column("id", uuid, primary_key=True),
        sa.Column("pair_id", uuid, sa.ForeignKey("nlp_tutoring_pairs.id"), nullable=False),
        sa.Column("knowledge_point_id", uuid),
        sa.Column("title", sa.String(128), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("reference_answer", sa.Text(), nullable=False),
        sa.Column("rubric", sa.JSON(), nullable=False),
        sa.Column("answer", sa.Text()),
        sa.Column("submitted_at", DATETIME(fsp=6)),
        sa.Column("ai_review", sa.JSON()),
        sa.Column("score", sa.Integer()),
        sa.Column("feedback", sa.Text()),
        sa.Column("reviewed_at", DATETIME(fsp=6)),
        created_at(),
    )
    op.create_index("ix_tutoring_assignment_pair", "nlp_tutoring_assignments", ["pair_id", "created_at"])
    op.create_table(
        "nlp_tutoring_messages",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("pair_id", uuid, sa.ForeignKey("nlp_tutoring_pairs.id"), nullable=False),
        sa.Column("sender_id", uuid, sa.ForeignKey("nlp_users.id"), nullable=False),
        sa.Column("client_id", uuid, nullable=False),
        sa.Column("assignment_id", uuid, sa.ForeignKey("nlp_tutoring_assignments.id")),
        sa.Column("body", sa.Text(), nullable=False),
        created_at(),
        sa.UniqueConstraint("pair_id", "sender_id", "client_id", name="uq_tutoring_message_retry"),
    )
    op.create_index("ix_tutoring_message_pair", "nlp_tutoring_messages", ["pair_id", "id"])


def downgrade() -> None:
    op.drop_table("nlp_tutoring_messages")
    op.drop_table("nlp_tutoring_assignments")
    op.drop_table("nlp_tutoring_pairs")
