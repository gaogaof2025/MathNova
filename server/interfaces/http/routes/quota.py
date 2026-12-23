import asyncio
import json
import logging
from datetime import date, datetime, timezone
from typing import Any, Literal

from fastapi import FastAPI, Header, Query, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from server.infrastructure.database.mysql.models import (
    ClassroomModel,
    RoleModel,
    UserModel,
    WorkspaceModel,
)
from server.interfaces.http.contracts import (
    QuotaAdjustmentBody,
    QuotaAlertStatusBody,
    QuotaBillingReconcileBody,
    QuotaBillingRepairBody,
    QuotaBindingBody,
    QuotaCreditOperationBody,
    QuotaGrantBody,
    QuotaGrantRevokeBody,
    QuotaPolicyBody,
    QuotaPolicyUpdateBody,
    QuotaPricingRuleBody,
    QuotaRoleCreditOperationBody,
    QuotaUsageArchiveBody,
)
from server.interfaces.http.helpers import (
    _is_quota_schema_mismatch,
    _problem,
    authorization_session_factory,
)
from server.interfaces.websocket.protocol import control_event
from server.modules.permissions.authorization import Permission, authorization_service
from server.modules.permissions.identity import AuthenticatedPrincipal
from server.modules.permissions.service import rbac_service
from server.modules.quota.errors import QuotaDomainError
from server.modules.quota.management import QuotaManagementService
from server.modules.quota.notifications import DEFAULT_QUOTA_SNAPSHOT_CHANNEL
from server.modules.quota.operations import QuotaOperationsService

logger = logging.getLogger(__name__)


def register_quota(app: FastAPI, hub, Principal, WriteClaims):
    async def quota_subject_exists(
        request: Request,
        *,
        subject_type: str,
        subject_id: str,
    ) -> bool:
        """Reject quota records that cannot ever participate in admission.

        Quota tables intentionally keep owner IDs as strings so they can also
        represent role-selected and legacy scopes.  The management API still
        needs to verify real RBAC subjects before writing a grant or binding;
        otherwise a successful write could create an allocation that no
        request can ever use.  Lightweight SQLite quota-only test apps do not
        have an authorization session factory, so they retain their isolated
        test behavior.
        """
        if subject_type == "default" and subject_id == "*":
            return True
        factory = getattr(request.app.state.gateway, "authorization_session_factory", None)
        if factory is None:
            return True
        model_by_type = {
            "role": RoleModel,
            "user": UserModel,
            "workspace": WorkspaceModel,
            "classroom": ClassroomModel,
        }
        model = model_by_type.get(subject_type)
        if model is None:
            return False
        # Quota policy bindings and role-wide gifts address roles by their
        # stable public code (for example ``student``), while the RBAC table
        # stores an internal UUID as ``id``.  Looking up a role by ``id``
        # would reject every valid role allocation in the production API.
        subject_column = model.code if subject_type == "role" else model.id
        criteria = [subject_column == subject_id, model.status == "active"]
        if model is UserModel:
            criteria.append(model.deleted_at.is_(None))
        async with factory() as session:
            return (await session.scalar(select(model.id).where(*criteria))) is not None

    async def require_quota_subject(
        request: Request,
        *,
        subject_type: str,
        subject_id: str,
    ) -> Response | None:
        if await quota_subject_exists(request, subject_type=subject_type, subject_id=subject_id):
            return None
        return _problem(
            request,
            status_code=422,
            code="quota_subject_not_found",
            title="额度主体不存在",
            detail=f"active {subject_type} subject {subject_id!r} does not exist",
        )

    def quota_management_for(request: Request) -> QuotaManagementService:
        service = getattr(request.app.state, "quota_management", None)
        if service is not None:
            return service
        quota_service = getattr(request.app.state.gateway, "quota_service", None)
        if quota_service is None:
            raise RuntimeError("Quota management requires the Phase 3 database schema")
        return QuotaManagementService(quota_service.engine)

    def quota_operations_for(request: Request) -> QuotaOperationsService:
        service = getattr(request.app.state, "quota_operations", None)
        if service is not None:
            return service
        quota_service = getattr(request.app.state.gateway, "quota_service", None)
        if quota_service is None:
            raise RuntimeError("Quota operations require the Phase 4 database schema")
        return QuotaOperationsService(quota_service.engine)

    async def audit_quota_change(
        request: Request,
        principal: AuthenticatedPrincipal,
        *,
        reason_code: str,
        resource_type: str,
        resource_id: str | None,
        detail: dict[str, Any],
    ) -> None:
        async with authorization_session_factory(request)() as session:
            async with session.begin():
                await rbac_service.audit(
                    session,
                    actor_user_id=principal.user_id,
                    target_user_id=(detail.get("owner_id") if detail.get("owner_type") == "user" else None),
                    decision="allow",
                    reason_code=reason_code,
                    permission_code=Permission.SYSTEM_QUOTA_MANAGE.value,
                    resource_type=resource_type,
                    resource_id=resource_id,
                    detail=detail,
                )

    async def emit_quota_snapshot(
        *,
        owner_type: str | None = None,
        owner_id: str | None = None,
    ) -> None:
        event = control_event(
            "usage.snapshot",
            payload={
                "owner_type": owner_type,
                "owner_id": owner_id,
                "refresh_required": True,
            },
        )
        redis_client = getattr(app.state, "quota_snapshot_redis", None)
        if redis_client is not None:
            try:
                await redis_client.publish(
                    getattr(
                        app.state,
                        "quota_snapshot_channel",
                        DEFAULT_QUOTA_SNAPSHOT_CHANNEL,
                    ),
                    json.dumps(
                        {
                            "owner_type": owner_type,
                            "owner_id": owner_id,
                            "refresh_required": True,
                        },
                        separators=(",", ":"),
                    ),
                )
                return
            except Exception:
                logger.exception("quota snapshot broadcast publish failed")
        if owner_type == "user" and owner_id:
            await hub.broadcast(event, user_id=owner_id)
        elif owner_type == "workspace" and owner_id:
            await hub.broadcast(event, workspace_id=owner_id)
        else:
            await hub.broadcast(event)

    def quota_domain_problem(request: Request, error: QuotaDomainError) -> JSONResponse:
        return _problem(
            request,
            status_code=status.HTTP_409_CONFLICT,
            code=error.code.value,
            title="Quota management conflict",
            detail=str(error),
        )

    @app.get("/api/v1/developer/quota/policies", tags=["quota"])
    async def list_quota_policies(
        request: Request,
        principal: Principal,
        code: str | None = Query(default=None, max_length=128),
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_READ)
        return {"items": await asyncio.to_thread(quota_management_for(request).list_policies, code=code)}

    @app.get("/api/v1/developer/quota/pricing-rules", tags=["quota"])
    async def list_quota_pricing_rules(
        request: Request,
        principal: Principal,
        pricing_key: str | None = Query(default=None, max_length=255),
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_READ)
        return {
            "items": await asyncio.to_thread(
                quota_management_for(request).list_pricing_rules,
                pricing_key=pricing_key,
            )
        }

    @app.get("/api/v1/developer/quota/pricing-rules/{pricing_rule_id}", tags=["quota"])
    async def get_quota_pricing_rule(
        pricing_rule_id: str,
        request: Request,
        principal: Principal,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_READ)
        try:
            return await asyncio.to_thread(
                quota_management_for(request).get_pricing_rule,
                pricing_rule_id,
            )
        except QuotaDomainError as error:
            return quota_domain_problem(request, error)

    @app.post(
        "/api/v1/developer/quota/pricing-rules",
        status_code=status.HTTP_201_CREATED,
        tags=["quota"],
    )
    async def create_quota_pricing_rule(
        body: QuotaPricingRuleBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        try:
            row = await asyncio.to_thread(
                quota_management_for(request).create_pricing_rule,
                **body.model_dump(),
                created_by=principal.user_id,
            )
        except QuotaDomainError as error:
            return quota_domain_problem(request, error)
        except ValueError as error:
            return _problem(
                request,
                status_code=422,
                code="quota_pricing_rule_invalid",
                title="价格规则创建失败",
                detail=str(error),
            )
        await audit_quota_change(
            request,
            principal,
            reason_code="quota_pricing_rule_created",
            resource_type="quota_pricing_rule",
            resource_id=row["pricing_rule_id"],
            detail={
                "pricing_key": row["pricing_key"],
                "version": row["version"],
            },
        )
        return row

    @app.delete("/api/v1/developer/quota/pricing-rules/{pricing_rule_id}", tags=["quota"])
    async def retire_quota_pricing_rule(
        pricing_rule_id: str,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        try:
            row = await asyncio.to_thread(
                quota_management_for(request).retire_pricing_rule,
                pricing_rule_id,
                actor_user_id=principal.user_id,
            )
        except QuotaDomainError as error:
            return quota_domain_problem(request, error)
        await audit_quota_change(
            request,
            principal,
            reason_code="quota_pricing_rule_retired",
            resource_type="quota_pricing_rule",
            resource_id=pricing_rule_id,
            detail={
                "pricing_key": row["pricing_key"],
                "version": row["version"],
            },
        )
        return row

    @app.get("/api/v1/developer/quota/policies/{policy_id}", tags=["quota"])
    async def get_quota_policy(policy_id: str, request: Request, principal: Principal):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_READ)
        try:
            return await asyncio.to_thread(quota_management_for(request).get_policy, policy_id)
        except QuotaDomainError as error:
            return quota_domain_problem(request, error)

    @app.post("/api/v1/developer/quota/policies", status_code=status.HTTP_201_CREATED, tags=["quota"])
    async def create_quota_policy(
        body: QuotaPolicyBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        try:
            row = await asyncio.to_thread(
                quota_management_for(request).create_policy,
                **body.model_dump(),
                created_by=principal.user_id,
            )
        except (QuotaDomainError, ValueError) as error:
            if isinstance(error, QuotaDomainError):
                return quota_domain_problem(request, error)
            return _problem(
                request, status_code=422, code="quota_policy_invalid", title="策略创建失败", detail=str(error)
            )
        await audit_quota_change(
            request,
            principal,
            reason_code="quota_policy_created",
            resource_type="quota_policy",
            resource_id=row["policy_id"],
            detail={"code": row["code"], "version": row["version"], "status": row["status"]},
        )
        await emit_quota_snapshot()
        return row

    @app.patch("/api/v1/developer/quota/policies/{policy_id}", tags=["quota"])
    async def update_quota_policy(
        policy_id: str,
        body: QuotaPolicyUpdateBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        try:
            row = await asyncio.to_thread(
                quota_management_for(request).update_policy,
                policy_id,
                actor_user_id=principal.user_id,
                **body.model_dump(exclude_unset=True),
            )
        except QuotaDomainError as error:
            return quota_domain_problem(request, error)
        except ValueError as error:
            return _problem(
                request, status_code=422, code="quota_policy_invalid", title="策略更新失败", detail=str(error)
            )
        await audit_quota_change(
            request,
            principal,
            reason_code="quota_policy_updated",
            resource_type="quota_policy",
            resource_id=policy_id,
            detail={"code": row["code"], "version": row["version"], "status": row["status"]},
        )
        await emit_quota_snapshot()
        return row

    # Keep DELETE for the REST CRUD contract and expose an explicit action
    # endpoint as well.  Some local reverse proxies reject DELETE even though
    # Uvicorn supports it; both paths execute the same audited archive logic.
    @app.post("/api/v1/developer/quota/policies/{policy_id}/archive", tags=["quota"])
    @app.delete("/api/v1/developer/quota/policies/{policy_id}", tags=["quota"])
    async def archive_quota_policy(
        policy_id: str,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        try:
            row = await asyncio.to_thread(
                quota_management_for(request).archive_policy,
                policy_id,
                actor_user_id=principal.user_id,
            )
        except QuotaDomainError as error:
            return quota_domain_problem(request, error)
        await audit_quota_change(
            request,
            principal,
            reason_code="quota_policy_archived",
            resource_type="quota_policy",
            resource_id=policy_id,
            detail={"code": row["code"], "version": row["version"], "status": row["status"]},
        )
        await emit_quota_snapshot()
        return row

    @app.post("/api/v1/developer/quota/policies/{policy_id}/publish", tags=["quota"])
    async def publish_quota_policy(
        policy_id: str,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        try:
            row = await asyncio.to_thread(
                quota_management_for(request).publish_policy,
                policy_id,
                actor_user_id=principal.user_id,
            )
        except QuotaDomainError as error:
            return quota_domain_problem(request, error)
        await audit_quota_change(
            request,
            principal,
            reason_code="quota_policy_published",
            resource_type="quota_policy",
            resource_id=policy_id,
            detail={"code": row["code"], "version": row["version"]},
        )
        await emit_quota_snapshot()
        return row

    @app.get("/api/v1/developer/quota/bindings", tags=["quota"])
    async def list_quota_bindings(
        request: Request,
        principal: Principal,
        subject_type: str | None = Query(default=None, max_length=16),
        subject_id: str | None = Query(default=None, max_length=128),
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_READ)
        return {
            "items": await asyncio.to_thread(
                quota_management_for(request).list_bindings,
                subject_type=subject_type,
                subject_id=subject_id,
            )
        }

    @app.get("/api/v1/developer/quota/bindings/{binding_id}", tags=["quota"])
    async def get_quota_binding(binding_id: str, request: Request, principal: Principal):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_READ)
        try:
            return await asyncio.to_thread(quota_management_for(request).get_binding, binding_id)
        except QuotaDomainError as error:
            return quota_domain_problem(request, error)

    @app.delete("/api/v1/developer/quota/bindings/{binding_id}", tags=["quota"])
    async def retire_quota_binding(
        binding_id: str,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        try:
            row = await asyncio.to_thread(
                quota_management_for(request).retire_binding,
                binding_id,
                actor_user_id=principal.user_id,
            )
        except QuotaDomainError as error:
            return quota_domain_problem(request, error)
        await audit_quota_change(
            request,
            principal,
            reason_code="quota_policy_binding_retired",
            resource_type="quota_policy_binding",
            resource_id=binding_id,
            detail={
                "subject_type": row["subject_type"],
                "subject_id": row["subject_id"],
                "status": row["status"],
            },
        )
        await emit_quota_snapshot()
        return row

    @app.post("/api/v1/developer/quota/bindings", status_code=status.HTTP_201_CREATED, tags=["quota"])
    async def bind_quota_policy(
        body: QuotaBindingBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        subject_error = await require_quota_subject(
            request,
            subject_type=body.subject_type,
            subject_id=body.subject_id,
        )
        if subject_error is not None:
            return subject_error
        try:
            row = await asyncio.to_thread(quota_management_for(request).bind_policy, **body.model_dump())
        except (QuotaDomainError, ValueError) as error:
            if isinstance(error, QuotaDomainError):
                return quota_domain_problem(request, error)
            return _problem(
                request,
                status_code=422,
                code="quota_binding_invalid",
                title="策略绑定失败",
                detail=str(error),
            )
        await audit_quota_change(
            request,
            principal,
            reason_code="quota_policy_bound",
            resource_type="quota_policy_binding",
            resource_id=row["binding_id"],
            detail={
                "subject_type": row["subject_type"],
                "subject_id": row["subject_id"],
                "policy_id": row["policy_id"],
            },
        )
        await emit_quota_snapshot()
        return row

    @app.get("/api/v1/developer/quota/grants", tags=["quota"])
    async def list_quota_grants(
        request: Request,
        principal: Principal,
        owner_type: str | None = Query(default=None, max_length=16),
        owner_id: str | None = Query(default=None, max_length=128),
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_READ)
        return {
            "items": await asyncio.to_thread(
                quota_management_for(request).list_grants,
                owner_type=owner_type,
                owner_id=owner_id,
            )
        }

    @app.get("/api/v1/developer/quota/grants/{grant_id}", tags=["quota"])
    async def get_quota_grant(grant_id: str, request: Request, principal: Principal):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_READ)
        try:
            return await asyncio.to_thread(quota_management_for(request).get_grant, grant_id)
        except QuotaDomainError as error:
            return quota_domain_problem(request, error)

    @app.post("/api/v1/developer/quota/grants", status_code=status.HTTP_201_CREATED, tags=["quota"])
    async def create_quota_grant(
        body: QuotaGrantBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        subject_error = await require_quota_subject(
            request,
            subject_type=body.owner_type,
            subject_id=body.owner_id,
        )
        if subject_error is not None:
            return subject_error
        try:
            row = await asyncio.to_thread(
                quota_management_for(request).create_grant,
                **body.model_dump(),
                created_by=principal.user_id,
            )
        except (QuotaDomainError, ValueError) as error:
            if isinstance(error, QuotaDomainError):
                return quota_domain_problem(request, error)
            return _problem(
                request,
                status_code=422,
                code="quota_grant_invalid",
                title="额度 Grant 创建失败",
                detail=str(error),
            )
        await audit_quota_change(
            request,
            principal,
            reason_code="quota_grant_created",
            resource_type="quota_grant",
            resource_id=row["grant_id"],
            detail={
                "owner_type": row["owner_type"],
                "owner_id": row["owner_id"],
                "allocated_micro": row["allocated_micro"],
            },
        )
        await emit_quota_snapshot(owner_type=row["owner_type"], owner_id=row["owner_id"])
        return row

    @app.post("/api/v1/developer/quota/grants/{grant_id}/revoke", tags=["quota"])
    @app.delete("/api/v1/developer/quota/grants/{grant_id}", tags=["quota"])
    async def revoke_quota_grant(
        grant_id: str,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
        body: QuotaGrantRevokeBody | None = None,
        idempotency_header: str | None = Header(default=None, alias="Idempotency-Key"),
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        idempotency_key = (
            body.idempotency_key if body is not None else idempotency_header or f"delete:{grant_id}"
        )
        try:
            row = await asyncio.to_thread(
                quota_management_for(request).revoke_grant,
                grant_id,
                actor_user_id=principal.user_id,
                idempotency_key=idempotency_key,
            )
        except QuotaDomainError as error:
            return quota_domain_problem(request, error)
        await audit_quota_change(
            request,
            principal,
            reason_code="quota_grant_revoked",
            resource_type="quota_grant",
            resource_id=grant_id,
            detail={"owner_type": row["owner_type"], "owner_id": row["owner_id"]},
        )
        await emit_quota_snapshot(owner_type=row["owner_type"], owner_id=row["owner_id"])
        return row

    @app.get("/api/v1/developer/quota/adjustments", tags=["quota"])
    async def list_quota_adjustments(
        request: Request,
        principal: Principal,
        owner_type: str | None = Query(default=None, max_length=16),
        owner_id: str | None = Query(default=None, max_length=128),
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_READ)
        return {
            "items": await asyncio.to_thread(
                quota_management_for(request).list_adjustments,
                owner_type=owner_type,
                owner_id=owner_id,
            )
        }

    @app.get("/api/v1/developer/quota/adjustments/{adjustment_id}", tags=["quota"])
    async def get_quota_adjustment(adjustment_id: str, request: Request, principal: Principal):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_READ)
        try:
            return await asyncio.to_thread(quota_management_for(request).get_adjustment, adjustment_id)
        except QuotaDomainError as error:
            return quota_domain_problem(request, error)

    @app.post("/api/v1/developer/quota/adjustments", status_code=status.HTTP_201_CREATED, tags=["quota"])
    async def create_quota_adjustment(
        body: QuotaAdjustmentBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        subject_error = await require_quota_subject(
            request,
            subject_type=body.owner_type,
            subject_id=body.owner_id,
        )
        if subject_error is not None:
            return subject_error
        try:
            row = await asyncio.to_thread(
                quota_management_for(request).create_adjustment,
                **body.model_dump(),
                actor_user_id=principal.user_id,
            )
        except (QuotaDomainError, ValueError) as error:
            if isinstance(error, QuotaDomainError):
                return quota_domain_problem(request, error)
            return _problem(
                request,
                status_code=422,
                code="quota_adjustment_invalid",
                title="手工调整失败",
                detail=str(error),
            )
        await audit_quota_change(
            request,
            principal,
            reason_code="quota_adjustment_created",
            resource_type="quota_adjustment",
            resource_id=row["adjustment_id"],
            detail={
                "owner_type": row["owner_type"],
                "owner_id": row["owner_id"],
                "amount_micro": row["amount_micro"],
                "reason": row["reason"],
            },
        )
        await emit_quota_snapshot(owner_type=row["owner_type"], owner_id=row["owner_id"])
        return row

    @app.get("/api/v1/developer/quota/daily-rollups", tags=["quota"])
    async def list_quota_daily_rollups(
        request: Request,
        principal: Principal,
        start: date = Query(...),
        end: date = Query(...),
        user_id: str | None = Query(default=None, max_length=128),
        workspace_id: str | None = Query(default=None, max_length=128),
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_READ)
        return {
            "items": await asyncio.to_thread(
                quota_operations_for(request).list_daily_rollups,
                start=start,
                end=end,
                user_id=user_id,
                workspace_id=workspace_id,
            )
        }

    @app.get("/api/v1/developer/quota/billing", tags=["quota"])
    async def list_quota_billing(
        request: Request,
        principal: Principal,
        reconciliation_status: str | None = Query(default=None, alias="status", max_length=16),
        limit: int = Query(default=100, ge=1, le=1000),
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_READ)
        return {
            "items": await asyncio.to_thread(
                quota_operations_for(request).list_billing_reconciliation,
                status=reconciliation_status,
                limit=limit,
            )
        }

    @app.post("/api/v1/developer/quota/billing/reconcile", tags=["quota"])
    async def reconcile_quota_billing(
        body: QuotaBillingReconcileBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        try:
            result = await asyncio.to_thread(
                quota_operations_for(request).reconcile_provider_billing,
                [item.model_dump() for item in body.statements],
            )
        except (QuotaDomainError, ValueError) as error:
            return _problem(
                request,
                status_code=422,
                code="quota_billing_invalid",
                title="账单对账失败",
                detail=str(error),
            )
        await audit_quota_change(
            request,
            principal,
            reason_code="quota_provider_billing_reconciled",
            resource_type="quota_provider_billing",
            resource_id=None,
            detail={"total": result["total"], "discrepancies": result["discrepancies"]},
        )
        return result

    @app.post("/api/v1/developer/quota/billing/{billing_id}/repair", tags=["quota"])
    async def repair_quota_billing(
        billing_id: str,
        body: QuotaBillingRepairBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        try:
            row = await asyncio.to_thread(
                quota_operations_for(request).repair_billing,
                billing_id,
                actor_user_id=principal.user_id,
                reason=body.reason,
                idempotency_key=body.idempotency_key,
            )
        except KeyError:
            return _problem(request, status_code=404, code="quota_billing_not_found", title="账单记录不存在")
        except (QuotaDomainError, ValueError) as error:
            return _problem(
                request,
                status_code=422,
                code="quota_billing_repair_invalid",
                title="账单修复失败",
                detail=str(error),
            )
        await audit_quota_change(
            request,
            principal,
            reason_code="quota_provider_billing_repaired",
            resource_type="quota_provider_billing",
            resource_id=billing_id,
            detail={"status": row["status"], "reason": body.reason},
        )
        await emit_quota_snapshot()
        return row

    @app.post("/api/v1/developer/quota/credits/gift", status_code=status.HTTP_201_CREATED, tags=["quota"])
    async def gift_quota_credits(
        body: QuotaCreditOperationBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        subject_error = await require_quota_subject(
            request,
            subject_type=body.owner_type,
            subject_id=body.owner_id,
        )
        if subject_error is not None:
            return subject_error
        try:
            row = await asyncio.to_thread(
                quota_operations_for(request).gift_credits,
                quota_management_for(request),
                **body.model_dump(),
                actor_user_id=principal.user_id,
            )
        except (QuotaDomainError, ValueError) as error:
            return _problem(
                request,
                status_code=422,
                code="quota_credit_gift_invalid",
                title="额度赠送失败",
                detail=str(error),
            )
        await audit_quota_change(
            request,
            principal,
            reason_code="quota_credit_gifted",
            resource_type="quota_credit_operation",
            resource_id=row["operation_id"],
            detail={
                "operation_type": "gift",
                "owner_type": row["owner_type"],
                "owner_id": row["owner_id"],
                "amount_micro": row["amount_micro"],
            },
        )
        await emit_quota_snapshot(owner_type=body.owner_type, owner_id=body.owner_id)
        return row

    @app.get("/api/v1/developer/quota/credits", tags=["quota"])
    async def list_quota_credit_operations(
        request: Request,
        principal: Principal,
        limit: int = Query(default=100, ge=1, le=1000),
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_READ)
        return {
            "items": await asyncio.to_thread(
                quota_operations_for(request).list_credit_operations,
                limit=limit,
            )
        }

    @app.post(
        "/api/v1/developer/quota/credits/gift-role", status_code=status.HTTP_201_CREATED, tags=["quota"]
    )
    async def gift_quota_credits_for_role(
        body: QuotaRoleCreditOperationBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        subject_error = await require_quota_subject(
            request,
            subject_type="role",
            subject_id=body.role_code,
        )
        if subject_error is not None:
            return subject_error
        try:
            row = await asyncio.to_thread(
                quota_operations_for(request).gift_credits_for_role,
                quota_management_for(request),
                **body.model_dump(),
                actor_user_id=principal.user_id,
            )
        except (QuotaDomainError, ValueError) as error:
            return _problem(
                request,
                status_code=422,
                code="quota_role_credit_gift_invalid",
                title="角色额度赠送失败",
                detail=str(error),
            )
        await audit_quota_change(
            request,
            principal,
            reason_code="quota_role_credit_gifted",
            resource_type="quota_role_credit_operation",
            resource_id=row["target_id"],
            detail={
                "operation_type": "gift",
                "role_code": row["target_id"],
                "recipient_count": row["recipient_count"],
                "amount_micro": body.amount_micro,
            },
        )
        # A role gift can touch many users and their connections may live on
        # different workers.  The hub treats this as a broadcast invalidation;
        # each connected client then refreshes its own user snapshot.
        await emit_quota_snapshot()
        return row

    @app.post("/api/v1/developer/quota/credits/reset", status_code=status.HTTP_201_CREATED, tags=["quota"])
    async def reset_quota_credits(
        body: QuotaCreditOperationBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        subject_error = await require_quota_subject(
            request,
            subject_type=body.owner_type,
            subject_id=body.owner_id,
        )
        if subject_error is not None:
            return subject_error
        try:
            row = await asyncio.to_thread(
                quota_operations_for(request).reset_credits,
                quota_management_for(request),
                **body.model_dump(),
                actor_user_id=principal.user_id,
            )
        except (QuotaDomainError, ValueError) as error:
            return _problem(
                request,
                status_code=422,
                code="quota_credit_reset_invalid",
                title="额度重置失败",
                detail=str(error),
            )
        await audit_quota_change(
            request,
            principal,
            reason_code="quota_credit_reset",
            resource_type="quota_credit_operation",
            resource_id=row["operation_id"],
            detail={
                "operation_type": "reset",
                "owner_type": row["owner_type"],
                "owner_id": row["owner_id"],
                "amount_micro": row["amount_micro"],
            },
        )
        await emit_quota_snapshot(owner_type=body.owner_type, owner_id=body.owner_id)
        return row

    @app.get("/api/v1/developer/quota/alerts", tags=["quota"])
    async def list_quota_alerts(
        request: Request,
        principal: Principal,
        alert_status: str | None = Query(default=None, alias="status", max_length=16),
        limit: int = Query(default=100, ge=1, le=1000),
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_READ)
        return {
            "items": await asyncio.to_thread(
                quota_operations_for(request).list_alerts,
                status=alert_status,
                limit=limit,
            )
        }

    @app.patch("/api/v1/developer/quota/alerts/{alert_id}", tags=["quota"])
    async def update_quota_alert(
        alert_id: str,
        body: QuotaAlertStatusBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        try:
            row = await asyncio.to_thread(
                quota_operations_for(request).update_alert,
                alert_id,
                status=body.status,
                actor_user_id=principal.user_id,
                reason=body.reason,
            )
        except KeyError:
            return _problem(request, status_code=404, code="quota_alert_not_found", title="告警不存在")
        except ValueError as error:
            return _problem(
                request,
                status_code=422,
                code="quota_alert_update_invalid",
                title="告警状态更新失败",
                detail=str(error),
            )
        await audit_quota_change(
            request,
            principal,
            reason_code="quota_alert_updated",
            resource_type="quota_alert",
            resource_id=alert_id,
            detail={"status": row["status"], "reason": body.reason},
        )
        return row

    @app.get("/api/v1/developer/quota/archive", tags=["quota"])
    async def list_quota_archive_batches(
        request: Request,
        principal: Principal,
        limit: int = Query(default=100, ge=1, le=1000),
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_READ)
        return {
            "items": await asyncio.to_thread(
                quota_operations_for(request).list_archive_batches,
                limit=limit,
            )
        }

    @app.post("/api/v1/developer/quota/archive", tags=["quota"])
    async def archive_quota_usage_events(
        body: QuotaUsageArchiveBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        result = await asyncio.to_thread(
            quota_operations_for(request).archive_usage_events,
            before=body.before,
            actor_user_id=principal.user_id,
            batch_size=body.batch_size,
        )
        if result["batch_id"] is not None:
            await audit_quota_change(
                request,
                principal,
                reason_code="quota_usage_archived",
                resource_type="quota_usage_archive_batch",
                resource_id=result["batch_id"],
                detail={"archived_events": result["archived_events"], "cutoff_at": result["cutoff_at"]},
            )
        return result

    @app.post("/api/v1/developer/quota/archive/purge", tags=["quota"])
    async def purge_quota_usage_events(
        body: QuotaUsageArchiveBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        try:
            result = await asyncio.to_thread(
                quota_operations_for(request).purge_archived_usage_events,
                before=body.before,
                actor_user_id=principal.user_id,
                batch_size=body.batch_size,
            )
        except ValueError as error:
            return _problem(
                request,
                status_code=422,
                code="quota_archive_purge_blocked",
                title="归档数据尚不能清理",
                detail=str(error),
            )
        await audit_quota_change(
            request,
            principal,
            reason_code="quota_usage_purged",
            resource_type="quota_usage_archive",
            resource_id="retention-purge",
            detail={"deleted_events": result["deleted_events"], "cutoff_at": result["cutoff_at"]},
        )
        return result

    @app.get("/api/v1/developer/quota/buckets", tags=["quota"])
    async def list_quota_buckets(
        request: Request,
        principal: Principal,
        owner_type: str | None = Query(default=None, max_length=16),
        owner_id: str | None = Query(default=None, max_length=128),
        limit: int = Query(default=200, ge=1, le=1000),
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_READ)
        return {
            "items": await asyncio.to_thread(
                quota_operations_for(request).list_buckets,
                owner_type=owner_type,
                owner_id=owner_id,
                limit=limit,
            )
        }

    @app.get("/api/v1/developer/quota/buckets/{bucket_id}/replay", tags=["quota"])
    async def replay_quota_bucket(bucket_id: str, request: Request, principal: Principal):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_READ)
        try:
            return (await asyncio.to_thread(quota_operations_for(request).replay_bucket, bucket_id)).as_dict()
        except KeyError:
            return _problem(
                request, status_code=404, code="quota_bucket_not_found", title="额度 Bucket 不存在"
            )

    @app.post("/api/v1/developer/quota/buckets/{bucket_id}/repair", tags=["quota"])
    async def repair_quota_bucket(
        bucket_id: str,
        body: QuotaBillingRepairBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        authorization_service.require(principal, Permission.SYSTEM_QUOTA_MANAGE)
        try:
            result = await asyncio.to_thread(
                quota_operations_for(request).repair_bucket,
                bucket_id,
                actor_user_id=principal.user_id,
                reason=body.reason,
                idempotency_key=body.idempotency_key,
            )
        except KeyError:
            return _problem(
                request, status_code=404, code="quota_bucket_not_found", title="额度 Bucket 不存在"
            )
        await audit_quota_change(
            request,
            principal,
            reason_code="quota_bucket_repaired",
            resource_type="quota_bucket",
            resource_id=bucket_id,
            detail=result.as_dict(),
        )
        await emit_quota_snapshot()
        return result.as_dict()

    @app.get("/api/v1/usage/me", tags=["usage"])
    async def usage_me(
        request: Request,
        principal: Principal,
        workspace_id: str | None = Query(default=None, max_length=128),
        days: int = Query(30, ge=1, le=365),
        granularity: Literal["day", "week"] = Query("day"),
    ):
        authorization_service.require(principal, Permission.QUOTA_USAGE_READ_SELF)
        if workspace_id is not None:
            principal.require_workspace(workspace_id)
        reader = getattr(request.app.state, "quota_usage_reader", None)
        if reader is None:
            return _problem(
                request,
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code="usage_unavailable",
                title="Usage persistence is unavailable",
            )
        return await asyncio.to_thread(
            reader.user_snapshot,
            principal.user_id,
            workspace_id=workspace_id,
            days=days,
            granularity=granularity,
        )

    @app.get("/api/v1/quota/me", tags=["quota"])
    async def quota_me(
        request: Request,
        principal: Principal,
        workspace_id: str | None = Query(default=None, max_length=128),
    ):
        authorization_service.require(principal, Permission.QUOTA_USAGE_READ_SELF)
        if workspace_id is not None:
            principal.require_workspace(workspace_id)
        quota_service = getattr(request.app.state, "quota_read_service", None)
        if quota_service is None:
            quota_service = getattr(request.app.state.gateway, "quota_service", None)
        if quota_service is None:
            return _problem(
                request,
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code="quota_unavailable",
                title="Quota persistence is unavailable",
            )
        classroom_ids = tuple(principal.classroom_ids)
        if workspace_id is not None and classroom_ids:
            factory = getattr(request.app.state.gateway, "authorization_session_factory", None)
            if factory is None:
                # A workspace-scoped snapshot must not trust an unscoped
                # classroom id list when the authorization store is absent.
                classroom_ids = ()
            else:
                async with factory() as session:
                    classroom_ids = tuple(
                        (
                            await session.scalars(
                                select(ClassroomModel.id).where(
                                    ClassroomModel.id.in_(classroom_ids),
                                    ClassroomModel.workspace_id == workspace_id,
                                    ClassroomModel.status == "active",
                                )
                            )
                        ).all()
                    )
        try:
            snapshot = await asyncio.to_thread(
                quota_service.snapshot,
                user_id=principal.user_id,
                workspace_id=workspace_id,
                classroom_ids=classroom_ids,
            )
            explanation = None
            management = getattr(request.app.state, "quota_management", None)
            if management is not None:
                try:
                    explanation = await asyncio.to_thread(
                        management.explain_policy,
                        user_id=principal.user_id,
                        workspace_id=workspace_id,
                        role_codes=tuple(principal.roles),
                        classroom_ids=classroom_ids,
                        at=datetime.now(timezone.utc),
                    )
                except QuotaDomainError:
                    # A new account may not have a policy yet; the balance itself
                    # remains useful and the developer can attach a policy later.
                    explanation = None
        except OperationalError as error:
            if not _is_quota_schema_mismatch(error):
                raise
            logger.error("Quota database schema is out of date: %s", error)
            return _problem(
                request,
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code="quota_schema_outdated",
                title="Quota database schema is outdated",
                detail="请先执行 alembic upgrade head，再重启服务。",
            )
        return {"quota": snapshot, "policy": explanation}
