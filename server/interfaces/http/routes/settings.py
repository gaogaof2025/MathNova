from fastapi import FastAPI, Request

from server.interfaces.http.contracts import UpdateSettingsBody
from server.interfaces.http.helpers import _public_runtime_settings
from server.interfaces.websocket.protocol import control_event


def register_settings(app: FastAPI, hub, Principal, WriteClaims):
    @app.get("/api/v1/settings", tags=["settings"])
    async def get_settings(request: Request, principal: Principal):
        preferences = await request.app.state.gateway.get_user_settings(principal)
        runtime_settings = _public_runtime_settings()
        runtime_settings["emotional_support_enabled"] = getattr(
            request.app.state.gateway, "emotional_support_enabled", False
        )
        return {"preferences": preferences, "runtime": runtime_settings}

    @app.patch("/api/v1/settings", tags=["settings"])
    async def update_settings(
        body: UpdateSettingsBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        changes = body.model_dump(exclude_none=True)
        if "default_workspace_id" in changes:
            principal.require_workspace(changes["default_workspace_id"])
        updated = await request.app.state.gateway.update_user_settings(principal, changes)
        await hub.broadcast(
            control_event("settings.updated", payload=updated),
            user_id=principal.user_id,
        )
        return updated
