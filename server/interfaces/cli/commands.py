"""CLI adapter for the lifecycle-owning Backend Gateway Core."""

from __future__ import annotations

import asyncio

from server.application.gateway.contracts import GatewayEventType, SubmitTurnRequest
from server.application.gateway.service import BackendGateway


def check_config() -> bool:
    from server.infrastructure.config.settings import settings

    config = settings.planner_llm
    # Model and key status are shown by the startup banner; fail fast here only
    # when the selected provider key is genuinely missing.
    if not config.get("api_key_configured"):
        env_name = config.get("api_key_env", "the selected Provider API key")
        print(f"Missing {env_name}; create .env in the project root.")
        return False
    return True


async def _input(prompt: str) -> str:
    return await asyncio.to_thread(input, prompt)


async def bootstrap_developer() -> None:
    """Provision the first developer without storing a fixed account in code."""
    from getpass import getpass

    from sqlalchemy import select

    from server.infrastructure.config.settings import settings
    from server.infrastructure.database.mysql import MySQLRuntime
    from server.infrastructure.database.mysql.models import (
        RoleModel,
        UserModel,
        UserRoleModel,
    )
    from server.modules.permissions.service import rbac_service
    from server.modules.users.schemas import UserCreate
    from server.modules.users.service import UserService

    username = (await _input("Developer username: ")).strip().lower()
    display_name = (await _input("Display name: ")).strip()
    password = await asyncio.to_thread(getpass, "Password (at least 8 characters): ")
    confirmation = await asyncio.to_thread(getpass, "Confirm password: ")
    if not username or not display_name or len(password) < 8 or password != confirmation:
        raise SystemExit("invalid username/display name/password confirmation")

    runtime = MySQLRuntime.from_runtime(settings.database_runtime)
    await runtime.start()
    try:
        async with runtime.session_factory.begin() as session:
            existing_developer = await session.scalar(
                select(UserModel.id)
                .join(UserRoleModel, UserRoleModel.user_id == UserModel.id)
                .join(RoleModel, RoleModel.id == UserRoleModel.role_id)
                .where(
                    RoleModel.code == "developer",
                    RoleModel.status == "active",
                    UserModel.status == "active",
                    UserModel.deleted_at.is_(None),
                )
            )
            if existing_developer is not None:
                raise SystemExit("an active developer already exists; use the developer platform")

            service = UserService(session)
            user = await session.scalar(
                select(UserModel).where(UserModel.username_lower == username).with_for_update()
            )
            if user is None:
                user = await service.create_user(
                    UserCreate(
                        username=username,
                        display_name=display_name,
                        password=password,
                    )
                )
            else:
                if user.deleted_at is not None or user.status != "active":
                    raise SystemExit("the requested username belongs to a disabled or deleted user")
                user.display_name = display_name
                await service.change_password(user.id, password)

            await rbac_service.replace_user_roles(
                session,
                user_id=user.id,
                role_codes={"developer"},
                assigned_by_user_id=None,
            )
            print(f"Developer account provisioned: {user.username}")
    finally:
        await runtime.close()


async def main() -> None:
    if not check_config():
        raise SystemExit(1)

    from getpass import getpass

    from server.infrastructure.config.settings import settings
    from server.modules.auth.service import DatabaseSessionAuth
    from server.modules.permissions.service import rbac_service
    from server.modules.sessions.service import DatabaseSessionService

    gateway = BackendGateway()
    await gateway.start()
    session_factory = gateway.authorization_session_factory
    if session_factory is None:
        await gateway.close()
        raise SystemExit("CLI chat requires MySQL persistence and a database-backed user")
    auth = DatabaseSessionAuth.from_config(settings.web_runtime)
    username = (await _input("Username: ")).strip()
    password = await asyncio.to_thread(getpass, "Password: ")
    token, claims = await auth.login(session_factory, username, password, client_key="cli")
    async with session_factory() as session:
        principal = await rbac_service.principal_for_user_id(session, claims.user_id)
    gateway.sessions = DatabaseSessionService(session_factory)
    existing_sessions = await gateway.sessions.list(principal)
    active_session_id = existing_sessions[0]["session_id"] if existing_sessions else None
    if not active_session_id:
        active_session_id = (
            await gateway.create_session(principal, workspace_id=claims.workspace_id, channel="cli")
        ).session_id

    print("Enter a question. Commands: /new, /sessions, /load <id>, /exit")
    try:
        while True:
            query = (await _input("\nYou: ")).strip()
            if not query:
                continue
            if query == "/exit":
                break
            if query == "/new":
                active_session_id = (
                    await gateway.create_session(
                        principal, workspace_id=claims.workspace_id, channel="cli"
                    )
                ).session_id
                print(f"[system] New session: {active_session_id}")
                continue
            if query == "/sessions":
                for session in await gateway.sessions.list(principal):
                    print(f"- {session['session_id']} | {session.get('last_active', 0)}")
                continue
            if query.startswith("/load "):
                target = query.split(maxsplit=1)[1]
                try:
                    await gateway.sessions.resolve(principal, target)
                except (FileNotFoundError, PermissionError):
                    print("[system] Session not found")
                else:
                    active_session_id = target
                    print(f"[system] Loaded: {target}")
                continue

            accepted = await gateway.submit_turn(
                principal,
                SubmitTurnRequest(session_id=active_session_id, content=query),
            )
            printed = False
            async for event in gateway.stream_events(principal, accepted.turn_id):
                if event.type != GatewayEventType.MESSAGE_DELTA:
                    continue
                if event.payload.get("channel") == "reasoning":
                    continue
                delta = event.payload.get("delta", "")
                if not delta:
                    continue
                if not printed:
                    print("\nAgent: ", end="", flush=True)
                    printed = True
                print(delta, end="", flush=True)
            if printed:
                print()
            else:
                turn = await gateway.get_turn(principal, accepted.turn_id)
                print(f"\nAgent: {turn.final_text or turn.error_message or ''}")
    finally:
        await gateway.close()
        await auth.revoke_token(session_factory, token)
