from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, Query, Request

from server.interfaces.http.contracts import (
    ReplaceRolePermissionsBody,
    ReplaceUserRolesBody,
)
from server.interfaces.http.helpers import (
    _rbac_http_error,
    authorization_session_factory,
)
from server.modules.permissions.authorization import Permission, authorization_service
from server.modules.permissions.catalog import permission_display, role_display
from server.modules.permissions.service import rbac_service


def register_permissions(app: FastAPI, hub, Principal, WriteClaims):
    @app.get("/api/v1/roles", tags=["rbac"])
    async def list_roles(request: Request, principal: Principal):
        authorization_service.require(principal, Permission.SYSTEM_ROLE_MANAGE)
        async with authorization_session_factory(request)() as session:
            roles = await rbac_service.role_catalog(session)
        items = []
        for row in roles:
            name, description = role_display(
                row.code,
                fallback_name=row.name,
                fallback_description=row.description,
            )
            items.append(
                {
                    "code": row.code,
                    "name": name,
                    "description": description,
                    "status": row.status,
                    "is_builtin": row.is_builtin,
                }
            )
        return {"items": items}

    @app.get("/api/v1/permissions", tags=["rbac"])
    async def list_permissions(request: Request, principal: Principal):
        authorization_service.require(principal, Permission.SYSTEM_PERMISSION_READ)
        async with authorization_session_factory(request)() as session:
            permissions = await rbac_service.permission_catalog(session)
        items = []
        for row in permissions:
            name, description = permission_display(
                row.code,
                fallback_name=row.name,
                fallback_description=row.description,
            )
            items.append(
                {
                    "code": row.code,
                    "name": name,
                    "description": description,
                    "status": row.status,
                }
            )
        return {"items": items}

    @app.get("/api/v1/users/{user_id}/roles", tags=["rbac"])
    async def get_user_roles(user_id: str, request: Request, principal: Principal):
        authorization_service.require(principal, Permission.SYSTEM_ROLE_MANAGE)
        try:
            async with authorization_session_factory(request)() as session:
                roles = await rbac_service.user_role_codes(session, user_id)
        except (KeyError, PermissionError, ValueError) as error:
            raise _rbac_http_error(error) from error
        return {"user_id": user_id, "role_codes": sorted(roles)}

    @app.put("/api/v1/users/{user_id}/roles", tags=["rbac"])
    async def replace_user_roles(
        user_id: str,
        body: ReplaceUserRolesBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_ROLE_MANAGE)
        try:
            async with authorization_session_factory(request)() as session:
                async with session.begin():
                    roles = await rbac_service.replace_user_roles(
                        session,
                        user_id=user_id,
                        role_codes=body.role_codes,
                        assigned_by_user_id=principal.user_id,
                    )
        except (KeyError, PermissionError, ValueError) as error:
            raise _rbac_http_error(error) from error
        await hub.close_user(user_id)
        return {"user_id": user_id, "role_codes": sorted(roles)}

    @app.get("/api/v1/system/roles/{role_code}/permissions", tags=["rbac"])
    async def get_role_permissions(role_code: str, request: Request, principal: Principal):
        authorization_service.require(principal, Permission.SYSTEM_PERMISSION_READ)
        try:
            async with authorization_session_factory(request)() as session:
                values = await rbac_service.role_permissions(session, role_code)
        except (KeyError, PermissionError, ValueError) as error:
            raise _rbac_http_error(error) from error
        return {"role_code": role_code, "permissions": {key: sorted(value) for key, value in values.items()}}

    @app.put("/api/v1/system/roles/{role_code}/permissions", tags=["rbac"])
    async def put_role_permissions(
        role_code: str,
        body: ReplaceRolePermissionsBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_ROLE_MANAGE)
        try:
            async with authorization_session_factory(request)() as session:
                async with session.begin():
                    user_ids = await rbac_service.replace_role_permissions(
                        session,
                        role_code=role_code,
                        permission_codes=body.permission_codes,
                        scopes=body.scopes,
                        actor_user_id=principal.user_id,
                    )
        except (KeyError, PermissionError, ValueError) as error:
            raise _rbac_http_error(error) from error
        for user_id in user_ids:
            await hub.close_user(user_id)
        return {"role_code": role_code, "permission_codes": sorted(body.permission_codes)}

    @app.get("/api/v1/system/menus/visible", tags=["rbac"])
    async def get_visible_menus(request: Request, principal: Principal):
        async with authorization_session_factory(request)() as session:
            menus = await rbac_service.visible_menus(session, principal)
        return {
            "items": [
                {
                    "id": item.id,
                    "parent_id": item.parent_id,
                    "type": item.menu_type,
                    "name": item.name,
                    "route_path": item.route_path,
                    "component_key": item.component_key,
                    "permission_id": item.permission_id,
                    "client_scope": item.client_scope,
                    "sort_order": item.sort_order,
                    "visible": item.visible,
                    "status": item.status,
                }
                for item in menus
            ]
        }

    @app.get("/api/v1/audit/authorization", tags=["rbac"])
    async def list_authorization_audit(
        request: Request,
        principal: Principal,
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0, le=1_000_000),
        actor_user_id: str | None = None,
        decision: str | None = Query(default=None, pattern="^(allow|deny)$"),
        reason_code: str | None = Query(default=None, min_length=1, max_length=64),
    ):
        authorization_service.require(principal, Permission.SYSTEM_AUDIT_READ)
        async with authorization_session_factory(request)() as session:
            rows, total = await rbac_service.audit_page(
                session,
                limit=limit,
                offset=offset,
                actor_user_id=actor_user_id,
                decision=decision,
                reason_code=reason_code,
            )
        return {
            "items": [
                {
                    "id": row.id,
                    "actor_user_id": row.actor_user_id,
                    "target_user_id": row.target_user_id,
                    "decision": row.decision,
                    "reason_code": row.reason_code,
                    "permission_code": row.permission_code,
                    "resource_type": row.resource_type,
                    "resource_id": row.resource_id,
                    "detail": row.detail_json,
                    "created_at": row.created_at,
                }
                for row in rows
            ],
            "total": total,
            "offset": offset,
            "limit": limit,
            "has_more": offset + len(rows) < total,
        }

    @app.get("/api/v1/audit/authorization/stats", tags=["rbac"])
    async def authorization_audit_stats(
        request: Request,
        principal: Principal,
        days: int = Query(default=30, ge=1, le=3650),
    ):
        authorization_service.require(principal, Permission.SYSTEM_AUDIT_READ)
        since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
        async with authorization_session_factory(request)() as session:
            summary = await rbac_service.audit_summary(session, since=since)
        return {"period_days": days, "since": since, **summary}

    @app.get("/api/v1/system/sessions/{session_id}/checkpoints/{checkpoint_id}", tags=["rbac"])
    async def read_sensitive_checkpoint(
        session_id: str, checkpoint_id: str, request: Request, principal: Principal
    ):
        # Runtime inspection alone is deliberately insufficient for prompt/output/checkpoint payloads.
        authorization_service.require(principal, Permission.SYSTEM_SENSITIVE_DATA_READ)
        async with authorization_session_factory(request)() as session:
            async with session.begin():
                checkpoint = await rbac_service.read_sensitive_checkpoint(
                    session,
                    session_id=session_id,
                    checkpoint_id=checkpoint_id,
                    actor_user_id=principal.user_id,
                    workspace_ids=principal.workspace_ids,
                )
                return {
                    "session_id": checkpoint.session_id,
                    "checkpoint_ns": checkpoint.checkpoint_ns,
                    "checkpoint_id": checkpoint.checkpoint_id,
                    "checkpoint": checkpoint.checkpoint_json,
                    "metadata": checkpoint.metadata_json,
                }
