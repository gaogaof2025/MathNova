"""Store original document metadata and durable object-deletion tasks."""

import sqlalchemy as sa
from alembic import op

revision = "0001_document_storage"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rag_documents",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("owner_user_id", sa.String(128), nullable=False),
        sa.Column("workspace_id", sa.String(128), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("format", sa.String(16), nullable=False),
        sa.Column("byte_size", sa.BigInteger, nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("bucket", sa.String(255), nullable=False),
        sa.Column("object_key", sa.Text, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("owner_user_id", "workspace_id", "sha256", name="uq_rag_documents_owner_content"),
        sa.CheckConstraint("status IN ('uploading', 'stored', 'failed')", name="ck_rag_documents_status"),
        sa.CheckConstraint("format IN ('pdf', 'markdown')", name="ck_rag_documents_format"),
        sa.CheckConstraint("byte_size > 0", name="ck_rag_documents_nonempty"),
    )
    op.create_index(
        "ix_rag_documents_stale_uploads", "rag_documents", ["updated_at"],
        postgresql_where=sa.text("status = 'uploading'"),
    )
    # Each row outlives its document until the object store confirms deletion.
    op.create_table(
        "rag_object_cleanup",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("bucket", sa.String(255), nullable=False),
        sa.Column("prefix", sa.Text, nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_error", sa.String(500)),
    )
    op.create_index("ix_rag_object_cleanup_due", "rag_object_cleanup", ["next_attempt_at"])
    # An already-authenticated request can reach PostgreSQL after the account
    # deletion outbox was processed. Retain only a digest to fence late writes.
    op.create_table("rag_deleted_owners", sa.Column("owner_digest", sa.String(64), primary_key=True))


def downgrade() -> None:
    op.drop_table("rag_deleted_owners")
    op.drop_table("rag_object_cleanup")
    op.drop_table("rag_documents")
