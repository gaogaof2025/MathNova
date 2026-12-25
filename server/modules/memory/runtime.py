"""Persistence of compression archives, independent of cross-session retrieval."""

from __future__ import annotations

from pathlib import Path


from server.infrastructure.config.settings import settings
from server.modules.sessions.context import SessionContext
from server.modules.memory.manager import MEMORY_DIR, MemoryManager
from server.modules.memory.mysql_manager import MySQLMemoryManager
from server.modules.memory.types import MemoryRuntimeConfig




class MemoryRuntime:
    def __init__(
        self,
        *,
        root: str | Path = MEMORY_DIR,
        config: MemoryRuntimeConfig | None = None,
    ) -> None:
        self.root = Path(root)
        self.config = config or MemoryRuntimeConfig()

    def manager(self, context: SessionContext) -> MySQLMemoryManager | MemoryManager:
        # A custom root is the explicit test/embedded-store seam retained by
        # the public runtime API. Production uses the durable MySQL store at
        # the configured default root; isolated roots must not require a
        # corresponding MySQL user/workspace fixture.
        if self.root.resolve() != Path(MEMORY_DIR).resolve():
            return MemoryManager(context, self.root)
        return MySQLMemoryManager(context)

    def archive_summary(
        self,
        context: SessionContext,
        *,
        source_id: str,
        summary: str,
        source_message_ids: tuple[str, ...] = (),
    ) -> None:
        if not self.config.enabled or context.agent_id != "coordinator":
            return
        manager = self.manager(context)
        manager.append_archive(
            source_id=source_id,
            summary=summary,
            source_message_ids=source_message_ids,
        )


global_memory_runtime = MemoryRuntime(
    config=MemoryRuntimeConfig.model_validate(settings.memory_runtime)
)
