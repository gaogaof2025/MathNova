from typing import Annotated

from fastapi import Depends, Header, Request, Security
from sqlalchemy import select

from server.infrastructure.database.mysql.models import UserModel
from server.modules.auth.service import DatabaseSessionClaims
from server.modules.auth.sessions import AuthenticationError, SessionClaims
from server.modules.permissions.identity import AuthenticatedPrincipal
from server.modules.permissions.service import rbac_service


def build_dependencies(auth, database_auth, cookie_auth):
    async def current_claims(
        request: Request,
        token: Annotated[str | None, Security(cookie_auth)],
    ) -> SessionClaims | DatabaseSessionClaims:
        factory = getattr(request.app.state.gateway, "authorization_session_factory", None)
        if not request.app.state.auth_injected:
            if factory is None:
                raise AuthenticationError("database authentication is unavailable")
            claims = await database_auth.authenticate(factory, token)
            request.state.auth_claims = claims
            return claims
        claims = auth.authenticate(token)
        request.state.auth_claims = claims
        return claims

    async def resolve_principal(
        request: Request, claims: SessionClaims | DatabaseSessionClaims
    ) -> AuthenticatedPrincipal:
        """Resolve roles and workspace membership from MySQL in production."""
        if isinstance(claims, DatabaseSessionClaims):
            factory = getattr(request.app.state.gateway, "authorization_session_factory", None)
            if factory is None:
                raise AuthenticationError("database authentication is unavailable")
            async with factory() as session:
                return await rbac_service.principal_for_user_id(session, claims.user_id)
        # Guests are deliberately anonymous and never require an nlp_users row.
        if claims.roles == frozenset({"guest"}):
            return claims.principal()
        session_factory = getattr(request.app.state.gateway, "authorization_session_factory", None)
        if session_factory is None:
            return claims.principal()
        async with session_factory() as session:
            return await rbac_service.principal_for_username(session, claims.user_id)

    async def current_principal(
        request: Request,
        claims: Annotated[SessionClaims | DatabaseSessionClaims, Depends(current_claims)],
    ) -> AuthenticatedPrincipal:
        return await resolve_principal(request, claims)

    async def account_identity(
        request: Request,
        claims: SessionClaims | DatabaseSessionClaims,
        principal: AuthenticatedPrincipal,
    ) -> tuple[str, str]:
        """Return stable human-readable account fields for the browser session."""
        if not isinstance(claims, DatabaseSessionClaims):
            # Injected/local authentication has no separate user-profile table.
            return principal.user_id, principal.user_id
        factory = getattr(request.app.state.gateway, "authorization_session_factory", None)
        if factory is None:
            raise AuthenticationError("database authentication is unavailable")
        async with factory() as session:
            row = (
                await session.execute(
                    select(UserModel.username, UserModel.display_name).where(
                        UserModel.id == principal.user_id,
                        UserModel.deleted_at.is_(None),
                    )
                )
            ).one_or_none()
        if row is None:
            raise AuthenticationError("authenticated user profile is unavailable")
        return row.username, row.display_name

    async def write_access(
        request: Request,
        claims: Annotated[SessionClaims | DatabaseSessionClaims, Depends(current_claims)],
        csrf_token: Annotated[str | None, Header(alias="X-CSRF-Token")] = None,
    ) -> SessionClaims | DatabaseSessionClaims:
        if isinstance(claims, DatabaseSessionClaims):
            database_auth.require_same_origin(request.headers.get("origin"), request.headers.get("host"))
            database_auth.require_csrf(claims, csrf_token)
        else:
            auth.require_same_origin(request.headers.get("origin"), request.headers.get("host"))
            auth.require_csrf(claims, csrf_token)
        return claims

    Principal = Annotated[AuthenticatedPrincipal, Depends(current_principal)]
    WriteClaims = Annotated[SessionClaims | DatabaseSessionClaims, Depends(write_access)]

    return Principal, WriteClaims, account_identity, current_claims, resolve_principal
