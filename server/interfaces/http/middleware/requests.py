import asyncio
import logging
import secrets

from fastapi import FastAPI, Request

from server.modules.permissions.audit import begin as begin_authorization_audit
from server.modules.permissions.audit import end as end_authorization_audit
from server.modules.permissions.service import rbac_service


def register_requests(app: FastAPI, auth, database_auth, web_config, cookie_secure):
    _pending_audit_tasks: set[asyncio.Task] = set()

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request.state.request_id = request.headers.get("x-request-id") or secrets.token_hex(16)
        audit_token, decisions = begin_authorization_audit()
        try:
            response = await call_next(request)
        finally:
            end_authorization_audit(audit_token)
        session_factory = getattr(request.app.state.gateway, "authorization_session_factory", None)
        audit_successful_reads = bool(web_config.get("audit_successful_reads", False))
        if session_factory is not None and decisions and response.status_code != 401:
            retained = [
                decision
                for decision in decisions
                # Denials and state-changing requests are always retained.
                # Successful GET/HEAD authorization checks are high-volume
                # telemetry; keep them opt-in because the endpoint-specific
                # audit events still record sensitive reads and writes.
                if not (
                    decision.decision == "allow"
                    and request.method in {"GET", "HEAD"}
                    and not audit_successful_reads
                )
            ]
            if retained:
                request_id = request.state.request_id

                async def flush_authorization_audit(
                    factory=session_factory,
                    decisions_to_write=retained,
                    rid=request_id,
                ) -> None:
                    try:
                        async with factory() as session:
                            async with session.begin():
                                for decision in decisions_to_write:
                                    await rbac_service.audit(
                                        session,
                                        actor_user_id=decision.actor_user_id,
                                        target_user_id=None,
                                        decision=decision.decision,
                                        reason_code="authorization_required",
                                        permission_code=decision.permission_code,
                                        resource_type=decision.resource_type,
                                        resource_id=decision.resource_id,
                                        detail={"workspace_id": decision.workspace_id, "request_id": rid},
                                    )
                    except Exception as audit_exc:
                        logging.getLogger("audit").warning("authorization audit flush failed: %s", audit_exc)

                # Defer the flush until after the request-scoped transaction
                # commits.  The audit INSERT takes a foreign-key S-lock on the
                # actor's ``nlp_users`` row, which the still-open write
                # transaction holds exclusively until dependency teardown
                # commits it — flushing synchronously here deadlocks (the
                # response cannot be sent, so the commit never runs).
                audit_task = asyncio.get_running_loop().create_task(flush_authorization_audit())
                _pending_audit_tasks.add(audit_task)
                audit_task.add_done_callback(_pending_audit_tasks.discard)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Cache-Control"] = "no-store"

        # Sliding session cookie: keep the browser cookie's Max-Age in step with
        # the server-side sliding expiry so a TTL increase also extends cookies
        # issued under the previous TTL.  Skip when the endpoint already touched
        # the cookie (login/guest set it, logout deletes it).
        active_auth = auth if request.app.state.auth_injected else database_auth
        claims = getattr(request.state, "auth_claims", None)
        cookie_already_set = any(
            header.split("=", 1)[0].strip().lower() == active_auth.cookie_name.lower()
            for header in response.headers.getlist("set-cookie")
        )
        if claims is not None and not cookie_already_set:
            token = request.cookies.get(active_auth.cookie_name)
            if token:
                response.set_cookie(
                    active_auth.cookie_name,
                    token,
                    max_age=active_auth.ttl_s,
                    httponly=True,
                    secure=cookie_secure,
                    samesite="lax",
                    path="/",
                )
        return response
