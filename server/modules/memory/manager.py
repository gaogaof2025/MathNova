"""Local compression archive storage."""

from __future__ import annotations

from server.infrastructure.config.paths import PROJECT_ROOT
import base64
import json
import os
import threading
import uuid
from pathlib import Path
from typing import Iterable

from server.modules.sessions.context import SessionContext
from server.modules.memory.types import MemoryArchiveRecord


_PROJECT_ROOT = PROJECT_ROOT
MEMORY_DIR = str(_PROJECT_ROOT / ".data" / "memory")
def _scope_key(*parts: str) -> str:
    raw = "\0".join(parts).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


class MemoryManager:
    """Persist per-session compression archives under the historical data root."""

    _locks_guard = threading.Lock()
    _locks: dict[str, threading.RLock] = {}

    def __init__(
        self,
        context: SessionContext | str | Path | None = None,
        memory_dir: str | Path | None = None,
    ) -> None:
        # Backwards compatible with the old ``MemoryManager(memory_dir)`` call.
        if isinstance(context, (str, Path)) and memory_dir is None:
            memory_dir = context
            context = None
        self.context = context or SessionContext(session_id="default_session")
        self.root = Path(memory_dir or MEMORY_DIR).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.archive_dir = self.root / "archives" / _scope_key(
            self.context.workspace_id, self.context.user_id
        )
        self.state_dir = self.root / "state" / _scope_key(
            self.context.workspace_id, self.context.user_id
        )
        self.archive_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def _lock_for(cls, path: Path) -> threading.RLock:
        key = str(path.resolve())
        with cls._locks_guard:
            return cls._locks.setdefault(key, threading.RLock())

    @staticmethod
    def _atomic_write(path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + f".{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("w", encoding="utf-8", newline="\n") as file:
                file.write(content)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    @property
    def archive_file(self) -> Path:
        return self.archive_dir / "history.jsonl"

    @property
    def curator_state_file(self) -> Path:
        return self.state_dir / "curator.json"

    def append_archive(
        self,
        *,
        source_id: str,
        summary: str,
        source_message_ids: Iterable[str] = (),
    ) -> MemoryArchiveRecord:
        clean_summary = summary.strip()
        if not clean_summary:
            raise ValueError("archive summary cannot be empty")
        with self._lock_for(self.archive_file):
            existing = self.read_archives()
            duplicate = next((row for row in existing if row.source_id == source_id), None)
            if duplicate:
                return duplicate
            record = MemoryArchiveRecord(
                cursor=max(
                    self._historical_cursor(),
                    max((row.cursor for row in existing), default=0),
                ) + 1,
                source_id=source_id,
                workspace_id=self.context.workspace_id,
                user_id=self.context.user_id,
                session_id=self.context.session_id,
                agent_id=self.context.agent_id,
                summary=clean_summary,
                source_message_ids=tuple(source_message_ids),
            )
            with self.archive_file.open("a", encoding="utf-8", newline="\n") as file:
                file.write(record.model_dump_json() + "\n")
                file.flush()
                os.fsync(file.fileno())
            return record

    def read_archives(
        self,
        *,
        since_cursor: int = 0,
        session_id: str | None = None,
    ) -> list[MemoryArchiveRecord]:
        if not self.archive_file.exists():
            return []
        records: list[MemoryArchiveRecord] = []
        for line in self.archive_file.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                record = MemoryArchiveRecord.model_validate_json(line)
            except Exception:
                continue
            if record.cursor <= since_cursor:
                continue
            if session_id is not None and record.session_id != session_id:
                continue
            records.append(record)
        return records

    def delete_session_archives(self, session_id: str) -> int:
        """Remove one session's short-term archives without touching durable topics."""
        if not self.archive_file.exists():
            return 0
        with self._lock_for(self.archive_file):
            records = self.read_archives()
            kept = [record for record in records if record.session_id != session_id]
            removed = len(records) - len(kept)
            if removed:
                content = "".join(record.model_dump_json() + "\n" for record in kept)
                self._atomic_write(self.archive_file, content)
            return removed

    def _historical_cursor(self) -> int:
        if not self.curator_state_file.exists():
            return 0
        try:
            data = json.loads(self.curator_state_file.read_text(encoding="utf-8"))
            return max(0, int(data.get("cursor", 0)))
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return 0
