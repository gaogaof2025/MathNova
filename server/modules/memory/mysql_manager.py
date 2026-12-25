"""MySQL-backed replacement for file-based scoped memory."""
from __future__ import annotations

import uuid
from typing import Any, Iterable

from sqlalchemy import create_engine, delete, func, select
from sqlalchemy.dialects.mysql import insert

from server.infrastructure.config.settings import settings
from server.modules.sessions.context import SessionContext
from server.infrastructure.database.mysql.models import MemoryArchiveModel
from server.modules.memory.types import MemoryArchiveRecord
from server.modules.storage.policy import StorageBucket
from server.modules.storage.quota import SyncStorageQuota

class MySQLMemoryManager:
    """Keeps the existing MemoryManager API while persisting only in MySQL."""

    def __init__(self, context: SessionContext | str | None = None, memory_dir: object = None) -> None:
        self.context = context if isinstance(context, SessionContext) else SessionContext(session_id="default_session")
        url = settings.NLP_AGENT_DATABASE_URL.strip()
        if not url:
            raise RuntimeError("NLP_AGENT_DATABASE_URL is required for memory storage")
        self._engine = create_engine(url.replace("mysql+aiomysql://", "mysql+pymysql://"), pool_pre_ping=True)

    def append_archive(self, *, source_id: str, summary: str, source_message_ids: Iterable[str] = ()) -> MemoryArchiveRecord:
        if not summary.strip():
            raise ValueError("archive summary cannot be empty")
        with self._engine.begin() as c:
            existing = c.execute(select(MemoryArchiveModel.__table__).where(MemoryArchiveModel.user_id == self.context.user_id, MemoryArchiveModel.workspace_id == self.context.workspace_id, MemoryArchiveModel.source_id == source_id)).mappings().first()
            if existing:
                return self._archive_mapping(existing)
            cursor = int(c.execute(select(func.coalesce(func.max(MemoryArchiveModel.cursor), 0)).where(MemoryArchiveModel.user_id == self.context.user_id, MemoryArchiveModel.workspace_id == self.context.workspace_id)).scalar_one()) + 1
            payload = {"summary": summary.strip(), "source_message_ids": list(source_message_ids)}
            row = {"id": str(uuid.uuid4()), "user_id": self.context.user_id, "workspace_id": self.context.workspace_id, "session_id": self.context.session_id, "source_id": source_id, "cursor": cursor, "payload_json": payload}
            quota = SyncStorageQuota(c, owner_user_id=self.context.user_id)
            reservation = quota.reserve(StorageBucket.CORE, len(str(payload).encode("utf-8")) + 256, resource_type="memory_archive", resource_key=source_id)
            c.execute(insert(MemoryArchiveModel).values(**row))
            quota.finalize(reservation, reconcile=True)
        return self._archive_mapping(row)

    def _archive_record(self, row: MemoryArchiveModel) -> MemoryArchiveRecord:
        return MemoryArchiveRecord(cursor=row.cursor, source_id=row.source_id, workspace_id=row.workspace_id, user_id=row.user_id, session_id=row.session_id, agent_id=self.context.agent_id, summary=str(row.payload_json.get("summary", "")), source_message_ids=tuple(row.payload_json.get("source_message_ids", [])))

    def _archive_mapping(self, row: Any) -> MemoryArchiveRecord:
        return MemoryArchiveRecord(cursor=row["cursor"], source_id=row["source_id"], workspace_id=row["workspace_id"], user_id=row["user_id"], session_id=row["session_id"], agent_id=self.context.agent_id, summary=str(row["payload_json"].get("summary", "")), source_message_ids=tuple(row["payload_json"].get("source_message_ids", [])))

    def read_archives(self, *, since_cursor: int = 0, session_id: str | None = None) -> list[MemoryArchiveRecord]:
        clauses = [MemoryArchiveModel.user_id == self.context.user_id, MemoryArchiveModel.workspace_id == self.context.workspace_id, MemoryArchiveModel.cursor > since_cursor]
        if session_id is not None: clauses.append(MemoryArchiveModel.session_id == session_id)
        with self._engine.connect() as c:
            rows = c.execute(select(MemoryArchiveModel.__table__).where(*clauses).order_by(MemoryArchiveModel.cursor)).mappings().all()
        return [self._archive_mapping(row) for row in rows]

    def delete_session_archives(self, session_id: str) -> int:
        with self._engine.begin() as c:
            count = int(c.execute(delete(MemoryArchiveModel).where(MemoryArchiveModel.session_id == session_id, MemoryArchiveModel.user_id == self.context.user_id, MemoryArchiveModel.workspace_id == self.context.workspace_id)).rowcount or 0)
            if count:
                SyncStorageQuota(c, owner_user_id=self.context.user_id).reconcile()
            return count
