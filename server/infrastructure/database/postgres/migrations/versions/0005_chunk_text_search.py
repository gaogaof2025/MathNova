"""Index the text and headings of learning-document chunks."""

from alembic import op

revision = "0005_chunk_text_search"
down_revision = "0004_chunk_embeddings"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE rag_chunks ADD COLUMN search_vector tsvector")
    op.execute("CREATE INDEX ix_rag_chunks_search_vector ON rag_chunks USING gin(search_vector)")


def downgrade():
    op.drop_index("ix_rag_chunks_search_vector", table_name="rag_chunks")
    op.drop_column("rag_chunks", "search_vector")
