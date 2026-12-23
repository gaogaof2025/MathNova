"""Private RustFS artifacts backed by an authenticated PostgreSQL record."""

import json
from hashlib import sha256
from io import BytesIO
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import text

from server.modules.documents.repository import _owner_lock
from server.modules.retrieval.repository import RETRIEVAL_READY_SQL


class MindMapGone(ValueError):
    pass


class MindMapStorage:
    def __init__(self, engine, store, bucket):
        self.engine = engine
        self.store = store
        self.bucket = bucket

    def lookup(self, context, map_id):
        with self.engine.connect() as conn:
            return conn.execute(text("""
                SELECT id, title, bucket, prefix, sources
                FROM rag_mind_maps WHERE id=:id AND owner_user_id=:owner
                  AND workspace_id=:workspace AND session_id=:session AND ready
            """), {**_scope(context), "id": map_id}).mappings().first()

    def session_for_owner(self, owner, map_id):
        with self.engine.connect() as conn:
            return conn.execute(text("""
                SELECT session_id, workspace_id FROM rag_mind_maps
                WHERE id=:id AND owner_user_id=:owner AND ready
            """), {"owner": owner, "id": map_id}).mappings().first()

    @staticmethod
    def artifact_id(context, turn_id, request_key):
        return uuid5(NAMESPACE_URL, json.dumps([
            "nova:mind-map", context.user_id, context.workspace_id, context.session_id,
            turn_id, request_key,
        ], ensure_ascii=False))

    def save(self, context, turn_id, request_key, title, sources, png, document_id=None, version_id=None):
        scope = _scope(context)
        map_id = self.artifact_id(context, turn_id, request_key)
        prefix = f"mind-maps/{map_id}/"
        if document_id is not None:
            prefix = f"documents/{document_id}/{prefix}"
        data = {
            **scope, "id": map_id, "title": title, "sources": json.dumps(sources, ensure_ascii=False),
            "bucket": self.bucket, "prefix": prefix, "document_id": document_id, "version_id": version_id,
        }
        # Reserve the permanent key before writing it so cleanup can find an
        # unfinished upload. The second transaction serializes publication and deletion.
        with self.engine.begin() as conn:
            digest = _owner_lock(conn, context.user_id)
            if conn.execute(text("SELECT 1 FROM rag_deleted_owners WHERE owner_digest=:digest"),
                            {"digest": digest}).scalar():
                raise MindMapGone("账号已注销。")
            if conn.execute(text("SELECT 1 FROM rag_mind_map_deleted_sessions WHERE session_digest=:digest"),
                            {"digest": _session_digest(context)}).scalar():
                raise MindMapGone("会话已删除。")
            if document_id is not None and not conn.execute(text(f"""
                SELECT 1 FROM rag_documents d JOIN rag_index_versions v ON v.document_id=d.id
                WHERE d.id=:document_id AND d.owner_user_id=:owner AND d.workspace_id=:workspace
                  AND d.status='stored' AND v.id=:version_id AND ({RETRIEVAL_READY_SQL})
            """), data).scalar():
                raise MindMapGone("教材已删除或索引已发生变化。")
            conn.execute(text("""
                INSERT INTO rag_mind_maps (id, owner_user_id, workspace_id, session_id,
                    document_id, version_id, title, sources, bucket, prefix)
                VALUES (:id, :owner, :workspace, :session, :document_id, :version_id,
                    :title, CAST(:sources AS jsonb), :bucket, :prefix)
                ON CONFLICT (id) DO NOTHING
            """), data)
        with self.engine.begin() as conn:
            _owner_lock(conn, context.user_id)
            row = conn.execute(text("""
                SELECT * FROM rag_mind_maps WHERE id=:id AND owner_user_id=:owner
                AND workspace_id=:workspace AND session_id=:session FOR UPDATE
            """), data).mappings().first()
            if row is None:
                raise MindMapGone("这张导图的来源已删除。")
            if not row["ready"]:
                if row["document_id"] != document_id or row["version_id"] != version_id:
                    raise MindMapGone("导图来源已经变化，请重新发送生成请求。")
                self.store.put_original(
                    row["bucket"], row["prefix"] + "map.png", BytesIO(png), "image/png", sha256(png).hexdigest(),
                )
                conn.execute(text("""
                    UPDATE rag_mind_maps
                    SET ready=true, title=:title, sources=CAST(:sources AS jsonb) WHERE id=:id
                """), data)
        return self.lookup(context, map_id)

    def delete_session(self, context):
        with self.engine.begin() as conn:
            _owner_lock(conn, context.user_id)
            conn.execute(text("""
                INSERT INTO rag_mind_map_deleted_sessions (session_digest) VALUES (:digest)
                ON CONFLICT DO NOTHING
            """), {"digest": _session_digest(context)})
            conn.execute(text("""
                WITH removed AS (
                    DELETE FROM rag_mind_maps
                    WHERE owner_user_id=:owner AND workspace_id=:workspace AND session_id=:session
                    RETURNING id, bucket, prefix
                )
                INSERT INTO rag_object_cleanup (id, bucket, prefix)
                SELECT id, bucket, prefix FROM removed ON CONFLICT DO NOTHING
            """), _scope(context))


def _scope(context):
    return {"owner": context.user_id, "workspace": context.workspace_id, "session": context.session_id}


def _session_digest(context):
    return sha256(json.dumps(_scope(context)).encode()).hexdigest()


def map_url(map_id, *, download=False):
    return f"/api/v1/learning/documents/mind-maps/{UUID(str(map_id))}/" + ("download" if download else "preview")
