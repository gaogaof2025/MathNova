"""Durable teaching facts, evidence and leased background jobs."""

from alembic import op
from server.infrastructure.database.mysql.models import (
    MemoryRecallModel,
    StudentProfileModel,
    PersonalizationEvidenceModel,
    PersonalizationJobModel,
)

revision = "20261222_59_personalization"
down_revision = "20261221_58_retire_monitor"
branch_labels = None
depends_on = None
TABLES = (
    MemoryRecallModel,
    StudentProfileModel,
    PersonalizationJobModel,
    PersonalizationEvidenceModel,
)


def upgrade():
    for model in TABLES:
        model.__table__.create(op.get_bind(), checkfirst=True)
    op.execute("""UPDATE nlp_user_preferences SET preferences_json=JSON_REMOVE(preferences_json,
        '$.theme','$.locale','$.reduce_motion','$.content_font_size','$.show_reasoning',
        '$.stream_render_interval_ms','$.model_profile')""")
    op.execute("""INSERT INTO nlp_personalization_jobs(user_id,workspace_id,kind,job_key,target)
        SELECT user_id,workspace_id,'legacy',CONCAT('legacy:',id),id FROM nlp_memory_documents
        WHERE scope IN ('user','workspace') ORDER BY updated_at,id""")


def downgrade():
    for model in reversed(TABLES):
        model.__table__.drop(op.get_bind(), checkfirst=True)
