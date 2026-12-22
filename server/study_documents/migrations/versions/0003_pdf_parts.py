"""Persist the page ranges and checkpoints of a split MinerU document."""

from alembic import op


revision = "0003_pdf_parts"
down_revision = "0002_document_chunks"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE rag_pdf_parts (
            version_id uuid NOT NULL REFERENCES rag_index_versions(id) ON DELETE CASCADE,
            ordinal integer NOT NULL CHECK (ordinal >= 1),
            page_start integer NOT NULL CHECK (page_start >= 1),
            page_end integer NOT NULL CHECK (page_end >= page_start),
            batch_id text,
            batch_started_at timestamptz,
            completed boolean NOT NULL DEFAULT false,
            CHECK ((batch_id IS NULL) = (batch_started_at IS NULL)),
            PRIMARY KEY (version_id, ordinal)
        )
    """)


def downgrade():
    op.drop_table("rag_pdf_parts")
