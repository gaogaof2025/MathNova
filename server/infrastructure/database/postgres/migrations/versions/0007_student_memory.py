"""Private, versioned dense index for teaching memories."""

from alembic import op
import sqlalchemy as sa

revision = "0007_student_memory"
down_revision = "0006_mind_maps"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    schema = connection.scalar(
        sa.text(
            "SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace WHERE e.extname='vector'"
        )
    )
    vector = connection.dialect.identifier_preparer.quote_schema(schema) + ".vector"
    op.execute(f"""CREATE TABLE student_memory_vectors(
        owner_user_id text NOT NULL,workspace_id text NOT NULL,memory_id text NOT NULL,
        revision bigint NOT NULL,embedding {vector}(1024) NOT NULL,
        PRIMARY KEY(owner_user_id,workspace_id,memory_id))""")


def downgrade():
    op.drop_table("student_memory_vectors")
