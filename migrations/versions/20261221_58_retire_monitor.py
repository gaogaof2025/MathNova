"""Retire local monitoring navigation."""
from alembic import op
import sqlalchemy as sa

revision = "20261221_58_retire_monitor"
down_revision = "20261221_57_retire_book"
branch_labels = None
depends_on = None

def upgrade():
    op.execute(sa.text("UPDATE nlp_menus SET status='disabled', visible=0 WHERE client_scope='monitor'"))

def downgrade():
    op.execute(sa.text("UPDATE nlp_menus SET status='active', visible=1 WHERE client_scope='monitor'"))
