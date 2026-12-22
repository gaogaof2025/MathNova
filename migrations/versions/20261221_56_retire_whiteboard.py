"""Retire the whiteboard feature while preserving historical drawing records."""

from alembic import op

revision = "20261221_56_retire_whiteboard"
down_revision = "20261221_55_concept_mastery"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.rename_table("nlp_whiteboard_library_items", "retired_whiteboard_library_items")
    op.rename_table("nlp_whiteboard_library_catalog_meta", "retired_whiteboard_library_catalog_meta")


def downgrade() -> None:
    op.rename_table("retired_whiteboard_library_catalog_meta", "nlp_whiteboard_library_catalog_meta")
    op.rename_table("retired_whiteboard_library_items", "nlp_whiteboard_library_items")
