"""Classify new turns without rewriting historical conversation records."""

import sqlalchemy as sa
from alembic import context, op


revision = "20261215_53_turn_reply_route"
down_revision = "20261215_52_retired_sandbox"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Early installations can create the table from the current ORM metadata.
    if context.is_offline_mode():
        # The exported MySQL script can only inspect the schema at execution time.
        op.execute("""
            SET @reply_route_ddl = IF(
                EXISTS (SELECT 1 FROM information_schema.columns
                        WHERE table_schema = DATABASE() AND table_name = 'nlp_turns'
                        AND column_name = 'reply_route'),
                'DO 0', 'ALTER TABLE nlp_turns ADD COLUMN reply_route VARCHAR(24) NULL'
            )
        """)
        op.execute("PREPARE add_reply_route FROM @reply_route_ddl")
        op.execute("EXECUTE add_reply_route")
        op.execute("DEALLOCATE PREPARE add_reply_route")
        return
    columns = sa.inspect(op.get_bind()).get_columns("nlp_turns")
    if any(column["name"] == "reply_route" for column in columns):
        return
    op.add_column("nlp_turns", sa.Column("reply_route", sa.String(length=24), nullable=True))


def downgrade() -> None:
    op.drop_column("nlp_turns", "reply_route")
