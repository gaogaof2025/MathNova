"""HTTP contracts for account-owned storage."""

from __future__ import annotations

from pydantic import BaseModel, Field


class StorageQuotaUpdateRequest(BaseModel):
    core_quota_bytes: int | None = Field(default=None, ge=0)
    files_quota_bytes: int | None = Field(default=None, ge=0)
    max_file_bytes: int | None = Field(default=None, ge=0)
    max_items: int | None = Field(default=None, ge=0)
    reason: str = Field(default="", max_length=500)
