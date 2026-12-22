"""Store evidence-backed mathematics assessments per completed turn."""
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME
from alembic import op

revision = "20261221_55_concept_mastery"
down_revision = "20261218_54_context_summary"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "nlp_student_concept_mastery",
        sa.Column("turn_id", sa.String(36, collation="ascii_bin"), sa.ForeignKey("nlp_turns.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("concept", sa.String(255), primary_key=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("evidence", sa.String(300), nullable=False),
        sa.Column("updated_at", DATETIME(fsp=6), server_default=sa.text("UTC_TIMESTAMP(6)"), nullable=False),
        comment="学习回合的数学知识点掌握证据。",
    )


def downgrade():
    op.drop_table("nlp_student_concept_mastery")
