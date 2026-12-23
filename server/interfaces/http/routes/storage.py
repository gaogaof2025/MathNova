"""Administrator storage quota API."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from server.interfaces.http.dependencies.auth import (
    Principal,
    WriteClaims,
    get_db_session,
)
from server.modules.storage.quota import StorageError, StorageQuotaExceeded
from server.modules.storage.schemas import StorageQuotaUpdateRequest
from server.modules.storage.service import (
    StorageAdminService,
    StorageValidationError,
)

router = APIRouter(prefix="/api/v1/storage", tags=["storage"])
DbSession = Annotated[AsyncSession, Depends(get_db_session)]


def _write_error(error: StorageError) -> HTTPException:
    if isinstance(error, StorageQuotaExceeded):
        return HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=str(error))
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error))


def _admin_service(db: AsyncSession, principal) -> StorageAdminService:
    try:
        return StorageAdminService(db, principal)
    except StorageValidationError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error


@router.get("/admin/usage")
async def get_admin_storage_usage(db: DbSession, principal: Principal) -> dict:
    return {"items": await _admin_service(db, principal).usage()}


@router.patch("/admin/accounts/{user_id}/quota")
async def update_admin_storage_quota(
    user_id: str,
    body: StorageQuotaUpdateRequest,
    db: DbSession,
    principal: Principal,
    _write: WriteClaims,
) -> dict:
    try:
        return await _admin_service(db, principal).update_quota(
            user_id,
            body.model_dump(exclude_unset=True),
            actor_user_id=principal.user_id,
            reason=body.reason,
        )
    except StorageError as error:
        raise _write_error(error) from error


@router.post("/admin/trash/purge")
async def purge_admin_storage_trash(
    db: DbSession,
    principal: Principal,
    _write: WriteClaims,
) -> dict:
    try:
        removed = await _admin_service(db, principal).purge_expired_trash()
        return {"removed": removed}
    except StorageError as error:
        raise _write_error(error) from error
