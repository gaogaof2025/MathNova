"""Validated contracts for scoped, file-based memory."""

from __future__ import annotations

import time
import uuid

from pydantic import BaseModel, ConfigDict, Field


class MemoryRuntimeConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: bool = True


class MemoryArchiveRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    archive_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    cursor: int = Field(ge=1)
    source_id: str
    workspace_id: str
    user_id: str
    session_id: str
    agent_id: str = "coordinator"
    summary: str = Field(min_length=1, max_length=64_000)
    source_message_ids: tuple[str, ...] = ()
    created_at: float = Field(default_factory=time.time)
