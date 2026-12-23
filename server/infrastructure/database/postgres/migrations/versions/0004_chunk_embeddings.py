"""Add resumable text embeddings linked to the current chunks."""

import sqlalchemy as sa
from alembic import op

from server.modules.documents.repository import DocumentMigrationError

revision = "0004_chunk_embeddings"
down_revision = "0003_pdf_parts"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    query = sa.text("""
        SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace
        WHERE e.extname='vector'
    """)
    vector_schema = connection.execute(query).scalar_one_or_none()
    if vector_schema is None:
        if not connection.execute(sa.text(
            "SELECT EXISTS (SELECT 1 FROM pg_available_extensions WHERE name='vector')"
        )).scalar_one():
            raise DocumentMigrationError("PostgreSQL 服务缺少 pgvector 扩展。请安装后重新运行 bootstrap-documents。")
        try:
            op.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
        except sa.exc.DBAPIError as error:
            if getattr(error.orig, "sqlstate", None) == "42501":
                raise DocumentMigrationError(
                    "请用 PostgreSQL 管理员账号在学习文档数据库执行 CREATE EXTENSION IF NOT EXISTS vector。"
                ) from None
            raise
        vector_schema = connection.execute(query).scalar_one()
    vector_type = connection.dialect.identifier_preparer.quote_schema(vector_schema) + ".vector"

    op.execute("""
        ALTER TABLE rag_index_versions
            ADD COLUMN embedding_status text NOT NULL DEFAULT 'queued'
                CHECK (embedding_status IN ('queued', 'processing', 'ready', 'failed')),
            ADD COLUMN embedding_count integer NOT NULL DEFAULT 0,
            ADD COLUMN embedding_attempts integer NOT NULL DEFAULT 0,
            ADD COLUMN embedding_due_at timestamptz NOT NULL DEFAULT now(),
            ADD COLUMN embedding_lease uuid,
            ADD COLUMN embedding_error text
    """)
    op.execute("""
        CREATE INDEX ix_rag_embeddings_due ON rag_index_versions(embedding_due_at)
        WHERE status='ready' AND embedding_status IN ('queued', 'processing')
    """)
    op.execute(f"""
        CREATE TABLE rag_chunk_embeddings (
            version_id uuid NOT NULL,
            ordinal integer NOT NULL,
            model text NOT NULL,
            embedding {vector_type}(1024) NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (version_id, ordinal),
            FOREIGN KEY (version_id, ordinal) REFERENCES rag_chunks(version_id, ordinal) ON DELETE CASCADE
        )
    """)


def downgrade():
    op.drop_table("rag_chunk_embeddings")
    op.drop_index("ix_rag_embeddings_due")
    op.execute("""
        ALTER TABLE rag_index_versions DROP COLUMN embedding_status, DROP COLUMN embedding_count,
            DROP COLUMN embedding_attempts, DROP COLUMN embedding_due_at,
            DROP COLUMN embedding_lease, DROP COLUMN embedding_error
    """)
