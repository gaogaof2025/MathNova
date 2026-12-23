"""Quarantine unapproved retrieval content and requeue legacy indexes."""
from alembic import op

revision = "0008_rag_security"
down_revision = "0007_student_memory"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE rag_chunks ADD COLUMN security_version integer NOT NULL DEFAULT 0")
    op.execute("""
        CREATE TABLE rag_security_quarantine (
            version_id uuid NOT NULL REFERENCES rag_index_versions(id) ON DELETE CASCADE,
            ordinal integer NOT NULL,
            content_hash varchar(64) NOT NULL,
            reason varchar(64) NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(version_id, ordinal)
        )
    """)
    # Legacy rows remain version 0 and cannot be recalled until the background scan.


def downgrade():
    op.execute("DROP TABLE rag_security_quarantine")
    op.execute("ALTER TABLE rag_chunks DROP COLUMN security_version")
