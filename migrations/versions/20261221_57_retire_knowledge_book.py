"""Retire the teacher-published knowledge book while preserving historical data."""

from alembic import context, op
from sqlalchemy import inspect

revision = "20261221_57_retire_book"
down_revision = "20261221_56_retire_whiteboard"
branch_labels = None
depends_on = None

_TABLES = ("knowledge_book_file_refs", "knowledge_book_files", "knowledge_book_assets", "knowledge_pages")


def upgrade() -> None:
    names = None if context.is_offline_mode() else set(inspect(op.get_bind()).get_table_names())
    for name in _TABLES:
        old, retired = "nlp_" + name, "retired_" + name
        if names is None or old in names:
            op.rename_table(old, retired)
        elif retired not in names:
            raise RuntimeError(f"Missing knowledge book table {old}")


def downgrade() -> None:
    for name in reversed(_TABLES):
        op.rename_table("retired_" + name, "nlp_" + name)
