"""Document one-to-one tutoring tables in MySQL."""

from alembic import op
import sqlalchemy as sa


revision = "20261209_50_tutoring_comments"
down_revision = "20261209_49_tutoring"
branch_labels = None
depends_on = None

COMMENTS = {
    "nlp_tutoring_pairs": "工作区内一对一师生绑定、归档状态及双方已读位置。",
    "nlp_tutoring_assignments": "师生绑定下布置的固定题目、提交、初评和教师批改结果。",
    "nlp_tutoring_messages": "一对一师生文字消息及其关联作业。",
}


def upgrade() -> None:
    for table, comment in COMMENTS.items():
        op.execute(sa.text(f"ALTER TABLE {table} COMMENT = '{comment}'"))


def downgrade() -> None:
    for table in COMMENTS:
        op.execute(sa.text(f"ALTER TABLE {table} COMMENT = ''"))
