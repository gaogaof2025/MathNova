from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from server.interfaces.http.contracts import LoginBody
from server.interfaces.http.dependencies.auth import get_db_session
from server.modules.auth.schemas import UserRegister
from server.modules.auth.service import DatabaseSessionClaims
from server.modules.auth.service import register_user as create_account
from server.modules.auth.sessions import (
    AuthenticationError,
    OriginRejectedError,
    SessionClaims,
)
from server.modules.users.errors import UserAlreadyExistsError


def register_auth(
    app: FastAPI,
    auth,
    database_auth,
    cookie_secure,
    hub,
    WriteClaims,
    account_identity,
    current_claims,
    resolve_principal,
):
    @app.post("/api/v1/auth/login", status_code=status.HTTP_200_OK, tags=["auth"])
    async def login(body: LoginBody, request: Request, response: Response):
        factory = getattr(request.app.state.gateway, "authorization_session_factory", None)
        if not request.app.state.auth_injected:
            if factory is None:
                raise AuthenticationError("database authentication is unavailable")
            database_auth.require_same_origin(request.headers.get("origin"), request.headers.get("host"))
            token, claims = await database_auth.login(
                factory,
                body.username,
                body.password,
                client_key=request.client.host if request.client else "unknown",
                previous_token=request.cookies.get(database_auth.cookie_name),
                workspace_id=body.workspace_id,
            )
        else:
            auth.require_same_origin(request.headers.get("origin"), request.headers.get("host"))
            token, claims = auth.login(
                body.username,
                body.password,
                client_key=request.client.host if request.client else "unknown",
                previous_token=request.cookies.get(auth.cookie_name),
            )
        response.set_cookie(
            auth.cookie_name,
            token,
            max_age=auth.ttl_s,
            httponly=True,
            secure=cookie_secure,
            samesite="lax",
            path="/",
        )
        resolved_principal = (
            await resolve_principal(request, claims) if isinstance(claims, DatabaseSessionClaims) else None
        )
        identity_principal = resolved_principal
        if identity_principal is None:
            assert isinstance(claims, SessionClaims)
            identity_principal = claims.principal()
        username, display_name = await account_identity(
            request,
            claims,
            identity_principal,
        )
        return {
            "user_id": claims.user_id,
            "username": username,
            "display_name": display_name,
            "workspace_ids": sorted(resolved_principal.workspace_ids)
            if resolved_principal is not None
            else sorted(claims.workspace_ids),
            "roles": sorted(resolved_principal.roles)
            if resolved_principal is not None
            else sorted(claims.roles),
            "permissions": sorted(resolved_principal.permissions) if resolved_principal is not None else [],
            "csrf_token": claims.csrf_token,
            "expires_at": claims.expires_at_epoch
            if isinstance(claims, DatabaseSessionClaims)
            else claims.expires_at,
            "ephemeral_secret": False if isinstance(claims, DatabaseSessionClaims) else auth.ephemeral_secret,
        }

    @app.get("/api/v1/auth/session", tags=["auth"])
    async def get_auth_session(
        request: Request, claims: Annotated[SessionClaims | DatabaseSessionClaims, Depends(current_claims)]
    ):
        if isinstance(claims, DatabaseSessionClaims):
            factory = getattr(request.app.state.gateway, "authorization_session_factory", None)
            if factory is None:
                raise AuthenticationError("database authentication is unavailable")
            csrf_token = await database_auth.restore_csrf(
                factory,
                claims,
                request.cookies.get(database_auth.cookie_name),
            )
            claims = DatabaseSessionClaims(**{**claims.__dict__, "csrf_token": csrf_token})
        principal = await resolve_principal(request, claims)
        username, display_name = await account_identity(request, claims, principal)
        return {
            "user_id": principal.user_id,
            "username": username,
            "display_name": display_name,
            "workspace_ids": sorted(principal.workspace_ids),
            "roles": sorted(principal.roles),
            "permissions": sorted(principal.permissions),
            "csrf_token": claims.csrf_token,
            "expires_at": claims.expires_at_epoch
            if isinstance(claims, DatabaseSessionClaims)
            else claims.expires_at,
        }

    @app.post("/api/v1/auth/register", status_code=status.HTTP_201_CREATED, tags=["auth"])
    async def register_user(body: UserRegister, db: Annotated[AsyncSession, Depends(get_db_session)]):
        try:
            user = await create_account(db, body)
        except UserAlreadyExistsError as error:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error

        return {
            "message": "User registered successfully",
            "user_id": user.id,
            "username": user.username,
            "display_name": user.display_name,
        }

    @app.post("/api/v1/auth/guest", status_code=status.HTTP_200_OK, tags=["auth"])
    async def guest_login(request: Request, response: Response):
        if not request.app.state.auth_injected:
            raise AuthenticationError("anonymous guest sessions are disabled; create a guest user")
        auth.require_same_origin(request.headers.get("origin"), request.headers.get("host"))
        token, claims = auth.issue_guest(previous_token=request.cookies.get(auth.cookie_name))
        response.set_cookie(
            auth.cookie_name,
            token,
            max_age=auth.ttl_s,
            httponly=True,
            secure=cookie_secure,
            samesite="lax",
            path="/",
        )
        return {
            "user_id": claims.user_id,
            "workspace_ids": [],
            "roles": ["guest"],
            "csrf_token": claims.csrf_token,
            "expires_at": claims.expires_at,
        }

    @app.post("/api/v1/auth/ws-ticket", status_code=status.HTTP_200_OK, tags=["auth"])
    async def create_ws_ticket(
        request: Request,
        claims: WriteClaims,
    ):
        if not isinstance(claims, DatabaseSessionClaims):
            # Legacy test/monitor adapters still authenticate the WebSocket by
            # the explicitly injected in-process session.  The production app
            # never takes this branch; returning a marker keeps old adapters
            # source-compatible while the real deployment requires DB tickets.
            return {"ticket": "legacy-injected-session", "expires_in": 0}
        factory = getattr(request.app.state.gateway, "authorization_session_factory", None)
        if factory is None:
            raise AuthenticationError("database authentication is unavailable")
        origin = request.headers.get("origin")
        if not origin:
            raise OriginRejectedError("Origin header is required")
        ticket = await database_auth.issue_ws_ticket(
            factory,
            claims,
            origin=origin,
            host=request.headers.get("host"),
        )
        return {"ticket": ticket, "expires_in": 60}

    @app.delete("/api/v1/auth/session", status_code=status.HTTP_204_NO_CONTENT, tags=["auth"])
    async def delete_auth_session(
        request: Request,
        response: Response,
        claims: WriteClaims,
    ):
        token = request.cookies.get(auth.cookie_name)
        if isinstance(claims, DatabaseSessionClaims):
            factory = getattr(request.app.state.gateway, "authorization_session_factory", None)
            if factory is None:
                raise AuthenticationError("database authentication is unavailable")
            session_fingerprint = database_auth.session_fingerprint_from_hash(claims.token_hash)
            await database_auth.revoke_token(factory, claims.token_hash)
        else:
            session_fingerprint = auth.token_fingerprint(token)
            auth.revoke(token)
        await hub.close_session(session_fingerprint)
        response.delete_cookie(auth.cookie_name, path="/", secure=cookie_secure, samesite="lax")

    @app.get("/api/v1/auth/sessions", tags=["auth"])
    async def list_auth_sessions(
        request: Request,
        claims: Annotated[SessionClaims | DatabaseSessionClaims, Depends(current_claims)],
    ):
        if not isinstance(claims, DatabaseSessionClaims):
            return {"items": []}
        factory = getattr(request.app.state.gateway, "authorization_session_factory", None)
        if factory is None:
            raise AuthenticationError("database authentication is unavailable")
        return {
            "items": await database_auth.list_user_sessions(
                factory, claims.user_id, current_session_id=claims.session_id
            )
        }

    @app.delete("/api/v1/auth/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["auth"])
    async def revoke_auth_session(
        session_id: str,
        request: Request,
        response: Response,
        claims: WriteClaims,
    ):
        if not isinstance(claims, DatabaseSessionClaims):
            raise AuthenticationError("database authentication is unavailable")
        factory = getattr(request.app.state.gateway, "authorization_session_factory", None)
        if factory is None:
            raise AuthenticationError("database authentication is unavailable")
        token_hash = await database_auth.revoke_session_id(
            factory, user_id=claims.user_id, session_id=session_id
        )
        if token_hash is None:
            raise AuthenticationError("authentication session is not owned by this user")
        await hub.close_session(database_auth.session_fingerprint_from_hash(token_hash))
        if session_id == claims.session_id:
            response.delete_cookie(auth.cookie_name, path="/", secure=cookie_secure, samesite="lax")
