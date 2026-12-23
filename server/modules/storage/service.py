"""Storage administration and retention."""

from __future__ import annotations

import shutil
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete, exists, func, select
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from server.infrastructure.config.settings import settings
from server.modules.permissions.identity import AuthenticatedPrincipal
from server.infrastructure.database.mysql.models import (
    AgentCheckpointModel,
    ConversationModel,
    ConversationTranscriptModel,
    LangGraphCheckpointBlobModel,
    LangGraphCheckpointModel,
    LangGraphCheckpointWriteModel,
    MemoryArchiveModel,
    MemoryDocumentModel,
    RoleModel,
    StorageAccountModel,
    StorageQuotaAuditModel,
    StorageReservationModel,
    UserModel,
    UserRoleModel,
    UserFileModel,
)
from server.runtime.tools.vision.input_resolver import DEFAULT_UPLOADS_ROOT

from .policy import policy_for_roles, policy_with_overrides, usage_ratio, usage_state
from .quota import AsyncStorageQuota, StorageError


class StorageValidationError(StorageError):
    """Raised for invalid storage administration requests."""


def storage_root() -> Path:
    configured = settings.NLP_AGENT_USER_FILES_ROOT.strip()
    return Path(configured).expanduser() if configured else settings.BASE_DIR / ".data" / "user-files"


async def purge_expired_storage_trash(db: AsyncSession, *, retention_days: int | None = None) -> int:
    """Delete trashed file rows and bytes after the retention window."""

    days = settings.NLP_AGENT_STORAGE_TRASH_RETENTION_DAYS if retention_days is None else max(0, retention_days)
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    items = (
        await db.scalars(
            select(UserFileModel).where(
                UserFileModel.status == "trashed",
                UserFileModel.deleted_at < cutoff,
            )
        )
    ).all()
    root = storage_root().resolve()
    for item in list(items):
        if item.storage_key:
            path = (storage_root() / item.storage_key).resolve()
            if root in path.parents:
                if item.kind == "folder" and path.is_dir():
                    shutil.rmtree(path)
                elif item.kind == "file":
                    path.unlink(missing_ok=True)
        await db.delete(item)
    if items:
        await db.flush()
    return len(items)


async def purge_expired_guest_data(db: AsyncSession) -> int:
    """Remove durable data for users that have remained guest-only too long."""

    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(
        days=max(1, settings.NLP_AGENT_GUEST_STORAGE_RETENTION_DAYS)
    )
    guest_ids = list(
        (
            await db.scalars(
                select(UserModel.id)
                .join(UserRoleModel, UserRoleModel.user_id == UserModel.id)
                .join(RoleModel, RoleModel.id == UserRoleModel.role_id)
                .where(
                    UserModel.status == "active",
                    UserModel.deleted_at.is_(None),
                    UserModel.created_at < cutoff,
                    RoleModel.code == "guest",
                    RoleModel.status == "active",
                    (UserRoleModel.expires_at.is_(None) | (UserRoleModel.expires_at > func.utc_timestamp())),
                    ~exists(
                        select(1)
                        .select_from(UserRoleModel)
                        .join(RoleModel, RoleModel.id == UserRoleModel.role_id)
                        .where(
                            UserRoleModel.user_id == UserModel.id,
                            RoleModel.code != "guest",
                            RoleModel.status == "active",
                            (UserRoleModel.expires_at.is_(None) | (UserRoleModel.expires_at > func.utc_timestamp())),
                        )
                    ),
                )
            )
        ).all()
    )
    removed = 0
    for user_id in guest_ids:
        session_ids = select(ConversationModel.id).where(ConversationModel.owner_user_id == user_id)
        for statement in (
            delete(ConversationTranscriptModel).where(ConversationTranscriptModel.session_id.in_(session_ids)),
            delete(AgentCheckpointModel).where(AgentCheckpointModel.owner_user_id == user_id),
            delete(LangGraphCheckpointModel).where(LangGraphCheckpointModel.owner_user_id == user_id),
            delete(LangGraphCheckpointBlobModel).where(LangGraphCheckpointBlobModel.owner_user_id == user_id),
            delete(LangGraphCheckpointWriteModel).where(LangGraphCheckpointWriteModel.owner_user_id == user_id),
            delete(MemoryDocumentModel).where(MemoryDocumentModel.user_id == user_id),
            delete(MemoryArchiveModel).where(MemoryArchiveModel.user_id == user_id),
            delete(UserFileModel).where(UserFileModel.owner_user_id == user_id),
            delete(StorageReservationModel).where(StorageReservationModel.owner_user_id == user_id),
            delete(StorageAccountModel).where(StorageAccountModel.owner_user_id == user_id),
            delete(ConversationModel).where(ConversationModel.owner_user_id == user_id),
        ):
            await db.execute(statement)
        for workspace_root in DEFAULT_UPLOADS_ROOT.glob("*") if DEFAULT_UPLOADS_ROOT.is_dir() else ():
            path = workspace_root / str(user_id)
            if path.is_dir():
                shutil.rmtree(path)
        personal_root = storage_root().resolve()
        if personal_root.is_dir():
            for workspace_root in personal_root.iterdir():
                if not workspace_root.is_dir():
                    continue
                path = (workspace_root / str(user_id)).resolve()
                if personal_root in path.parents and path.is_dir():
                    shutil.rmtree(path)
        removed += 1
    if guest_ids:
        await db.flush()
    return removed


async def reconcile_all_storage_accounts(db: AsyncSession) -> int:
    """Rebuild every account ledger once after deployment/startup.

    This is intentionally account-wide rather than request-triggered: legacy
    rows must count before the first write by a user, including users who are
    currently inactive and therefore would never hit a request path.
    """

    user_ids = list((await db.scalars(select(UserModel.id))).all())
    for user_id in user_ids:
        await AsyncStorageQuota(db, owner_user_id=str(user_id), roles=None).reconcile()
    return len(user_ids)


class StorageAdminService:
    """Low-volume administrator read/write seam for account quotas."""

    def __init__(self, db: AsyncSession, principal: AuthenticatedPrincipal) -> None:
        if not (set(principal.roles) & {"admin", "developer"}):
            raise StorageValidationError("只有管理员或开发者可以管理账户配额")
        self.db = db

    @staticmethod
    def _bucket(used: int, quota: int, reserved: int = 0) -> dict[str, int | float | str]:
        effective = max(0, used) + max(0, reserved)
        return {
            "used_bytes": effective,
            "committed_used_bytes": max(0, used),
            "reserved_bytes": max(0, reserved),
            "quota_bytes": quota,
            "used_ratio": round(usage_ratio(effective, quota), 4),
            "state": usage_state(effective, quota),
            "over_quota": effective > quota,
        }

    async def usage(self) -> list[dict]:
        users = list(
            (
                await self.db.scalars(
                    select(UserModel)
                    .where(UserModel.status == "active", UserModel.deleted_at.is_(None))
                    .order_by(UserModel.username)
                )
            ).all()
        )
        items: list[dict] = []
        for user in users:
            role_rows = await self.db.scalars(
                select(RoleModel.code)
                .join(UserRoleModel, UserRoleModel.role_id == RoleModel.id)
                .where(
                    UserRoleModel.user_id == user.id,
                    RoleModel.status == "active",
                    (UserRoleModel.expires_at.is_(None) | (UserRoleModel.expires_at > func.utc_timestamp())),
                )
            )
            roles = frozenset(role_rows.all())
            quota = AsyncStorageQuota(self.db, owner_user_id=user.id, roles=roles)
            await quota.reconcile()
            account = await self.db.scalar(
                select(StorageAccountModel).where(StorageAccountModel.owner_user_id == user.id)
            )
            if account is None:
                continue
            policy = policy_with_overrides(
                policy_for_roles(roles),
                {
                    "core_quota_bytes": account.core_quota_override_bytes,
                    "files_quota_bytes": account.files_quota_override_bytes,
                    "max_file_bytes": account.max_file_override_bytes,
                    "max_items": account.max_items_override,
                },
            )
            items.append(
                {
                    "user_id": user.id,
                    "username": user.username,
                    "display_name": user.display_name,
                    "roles": sorted(roles),
                    "core": self._bucket(account.core_used_bytes, policy.core_quota_bytes, account.core_reserved_bytes),
                    "files": self._bucket(account.files_used_bytes, policy.files_quota_bytes, account.files_reserved_bytes),
                    "overrides": {
                        "core_quota_bytes": account.core_quota_override_bytes,
                        "files_quota_bytes": account.files_quota_override_bytes,
                        "max_file_bytes": account.max_file_override_bytes,
                        "max_items": account.max_items_override,
                    },
                }
            )
        return items

    async def update_quota(
        self,
        user_id: str,
        values: dict[str, int | None],
        *,
        actor_user_id: str,
        reason: str = "",
    ) -> dict:
        user = await self.db.scalar(
            select(UserModel).where(UserModel.id == user_id, UserModel.status == "active")
        )
        if user is None:
            raise StorageValidationError("目标用户不存在")
        await self.db.execute(
            insert(StorageAccountModel)
            .values(id=str(uuid.uuid4()), owner_user_id=user_id)
            .on_duplicate_key_update(id=StorageAccountModel.id)
        )
        account = await self.db.scalar(
            select(StorageAccountModel).where(StorageAccountModel.owner_user_id == user_id).with_for_update()
        )
        if account is None:
            raise StorageError("storage account ledger row is unavailable")
        previous = {
            "core_quota_bytes": account.core_quota_override_bytes,
            "files_quota_bytes": account.files_quota_override_bytes,
            "max_file_bytes": account.max_file_override_bytes,
            "max_items": account.max_items_override,
        }
        if "core_quota_bytes" in values:
            account.core_quota_override_bytes = values["core_quota_bytes"]
        if "files_quota_bytes" in values:
            account.files_quota_override_bytes = values["files_quota_bytes"]
        if "max_file_bytes" in values:
            account.max_file_override_bytes = values["max_file_bytes"]
        if "max_items" in values:
            account.max_items_override = values["max_items"]
        current = {
            "core_quota_bytes": account.core_quota_override_bytes,
            "files_quota_bytes": account.files_quota_override_bytes,
            "max_file_bytes": account.max_file_override_bytes,
            "max_items": account.max_items_override,
        }
        self.db.add(
            StorageQuotaAuditModel(
                id=str(uuid.uuid4()),
                actor_user_id=actor_user_id,
                target_user_id=user_id,
                previous_values=previous,
                new_values=current,
                reason=reason.strip() or "未提供原因",
            )
        )
        await self.db.flush()
        return {
            "user_id": user_id,
            "overrides": current,
            "audit_reason": reason.strip() or "未提供原因",
        }

    async def purge_expired_trash(self, *, retention_days: int | None = None) -> int:
        return await purge_expired_storage_trash(self.db, retention_days=retention_days)
