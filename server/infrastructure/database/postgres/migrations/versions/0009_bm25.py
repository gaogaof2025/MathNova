"""Store exact lexical term counts for BM25 without regenerating vectors."""
from alembic import op
from sqlalchemy import text

revision = "0009_bm25"
down_revision = "0008_rag_security"
branch_labels = None
depends_on = None


def upgrade():
    from server.modules.retrieval.terms import index_terms

    op.execute("ALTER TABLE rag_chunks ADD COLUMN bm25_terms jsonb")
    op.execute("ALTER TABLE rag_chunks ADD COLUMN bm25_length integer CHECK (bm25_length >= 0)")
    conn = op.get_bind()
    while True:
        rows = conn.execute(text("""
            SELECT c.version_id,c.ordinal,c.content,c.heading_path,d.filename
            FROM rag_chunks c JOIN rag_index_versions v ON v.id=c.version_id
            JOIN rag_documents d ON d.id=v.document_id
            WHERE c.bm25_length IS NULL AND c.security_version=1
            ORDER BY c.version_id,c.ordinal LIMIT 250
        """)).mappings().all()
        if not rows:
            break
        conn.execute(text("""
            UPDATE rag_chunks SET bm25_terms=CAST(:bm25_terms AS jsonb),bm25_length=:bm25_length
            WHERE version_id=:version_id AND ordinal=:ordinal
        """), [{"version_id": row["version_id"], "ordinal": row["ordinal"],
                  **index_terms(row["filename"], row["heading_path"], row["content"])} for row in rows])


def downgrade():
    op.execute("ALTER TABLE rag_chunks DROP COLUMN bm25_length")
    op.execute("ALTER TABLE rag_chunks DROP COLUMN bm25_terms")
