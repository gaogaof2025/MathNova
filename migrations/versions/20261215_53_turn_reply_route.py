"""Classify new turns without rewriting historical conversation records."""

import sqlalchemy as sa
from alembic import op


revision = "20261215_53_turn_reply_route"
down_revision = "20261215_52_retired_sandbox"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("nlp_turns", sa.Column("reply_route", sa.String(length=24), nullable=True))


def downgrade() -> None:
    op.drop_column("nlp_turns", "reply_route")
