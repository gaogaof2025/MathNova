"""Compatibility entry point for explicit memory curation.

Legacy archive curation only. Teaching turns use modules.personalization.extractor.
"""

from server.modules.sessions.context import SessionContext
from server.modules.memory.runtime import global_memory_runtime


async def extract_memories(app, session_id: str, last_processed_len: int = 0) -> None:
    del app, last_processed_len
    await global_memory_runtime.curate_now(SessionContext(session_id=session_id))
