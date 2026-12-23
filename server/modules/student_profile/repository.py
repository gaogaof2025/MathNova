from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert
from server.infrastructure.database.mysql.models import StudentProfileModel as Profile


def load(conn, user):
    return conn.scalar(select(Profile.facts).where(Profile.user_id == user)) or {}


def save(conn, user, facts):
    stmt = insert(Profile).values(user_id=user, facts=facts)
    conn.execute(stmt.on_duplicate_key_update(facts=facts))
