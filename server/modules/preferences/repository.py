"""Keep public workspace selection separate from internal teaching data."""

from sqlalchemy import select, func
from sqlalchemy.dialects.mysql import insert
from server.infrastructure.database.mysql.models import UserPreferenceModel as Pref


def load(conn, user):
    data = conn.scalar(select(Pref.preferences_json).where(Pref.user_id == user)) or {}
    return data.get("teaching", {})


def update(conn, user, key, value):
    if key not in {"teaching", "default_workspace_id"}:
        raise ValueError("Unknown preference")
    stmt = insert(Pref).values(user_id=user, preferences_json={key: value}, revision=1)
    conn.execute(
        stmt.on_duplicate_key_update(
            preferences_json=func.json_set(
                Pref.preferences_json,
                "$." + key,
                func.json_extract(stmt.inserted.preferences_json, "$." + key),
            ),
            revision=Pref.revision + 1,
            updated_at=func.utc_timestamp(6),
        )
    )
