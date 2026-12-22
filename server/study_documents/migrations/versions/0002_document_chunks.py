"""Persist resumable ingestion jobs and their published chunks in PostgreSQL."""

from alembic import op

revision = "0002_document_chunks"
down_revision = "0001_document_storage"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE rag_index_versions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            document_id uuid UNIQUE NOT NULL REFERENCES rag_documents(id) ON DELETE CASCADE,
            status text NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued','processing','ready','failed')),
            lease uuid, due_at timestamptz NOT NULL DEFAULT now(),
            batch_id text, batch_started_at timestamptz, attempts integer NOT NULL DEFAULT 0,
            chunk_count integer NOT NULL DEFAULT 0, image_failures integer NOT NULL DEFAULT 0,
            error text
        )
    """)
    op.execute("""CREATE INDEX ix_rag_versions_due ON rag_index_versions(due_at)
                  WHERE status IN ('queued','processing')""")
    op.execute("""
        CREATE TABLE rag_chunks (
            version_id uuid NOT NULL REFERENCES rag_index_versions(id) ON DELETE CASCADE,
            ordinal integer NOT NULL, content text NOT NULL,
            token_count integer NOT NULL CHECK(token_count BETWEEN 1 AND 512),
            heading_path text[] NOT NULL, line_start integer NOT NULL, line_end integer NOT NULL,
            page_start integer, page_end integer, images text[] NOT NULL,
            PRIMARY KEY (version_id, ordinal)
        )
    """)


def downgrade():
    op.drop_table("rag_chunks")
    op.drop_table("rag_index_versions")
