"""Store private mind maps and their sources."""

from alembic import op

revision = "0006_mind_maps"
down_revision = "0005_chunk_text_search"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE rag_mind_maps (
            id uuid PRIMARY KEY,
            owner_user_id text NOT NULL,
            workspace_id text NOT NULL,
            session_id text NOT NULL,
            document_id uuid REFERENCES rag_documents(id) ON DELETE CASCADE,
            version_id uuid,
            title text NOT NULL,
            sources jsonb NOT NULL,
            bucket text NOT NULL,
            prefix text NOT NULL,
            ready boolean NOT NULL DEFAULT false
        )
    """)
    op.execute("CREATE INDEX ix_rag_mind_maps_session ON rag_mind_maps(owner_user_id, workspace_id, session_id)")
    op.execute("CREATE INDEX ix_rag_mind_maps_document ON rag_mind_maps(document_id)")
    op.execute("CREATE TABLE rag_mind_map_deleted_sessions (session_digest char(64) PRIMARY KEY)")


def downgrade():
    op.drop_table("rag_mind_map_deleted_sessions")
    op.drop_table("rag_mind_maps")
