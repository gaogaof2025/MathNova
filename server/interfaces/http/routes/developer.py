from fastapi import FastAPI, Request

from server.interfaces.http.contracts import (
    McpServerBody,
    ModelConfigBody,
    SkillBody,
    UpdateCustomToolsBody,
    UpdateModelPresetsBody,
    UpdateToolPoliciesBody,
    WorkerProfileBody,
)
from server.interfaces.http.developer import developer_health, developer_snapshot
from server.interfaces.http.developer_runtime import (
    delete_mcp_server,
    delete_skill,
    delete_worker_profile,
    read_skill,
    test_mcp_server,
    update_custom_tools,
    update_model_presets,
    update_tool_policies,
    upsert_mcp_server,
    upsert_model_preset,
    upsert_model_profile,
    upsert_model_provider,
    upsert_model_route,
    upsert_skill,
    upsert_worker_profile,
)
from server.modules.permissions.authorization import Permission, authorization_service


def register_developer(app: FastAPI, Principal, WriteClaims):
    @app.get("/api/v1/developer/snapshot", tags=["developer"])
    async def get_developer_snapshot(request: Request, principal: Principal):
        return await developer_snapshot(principal, request.app.state.gateway)

    @app.get("/api/v1/developer/health", tags=["developer"])
    async def get_developer_health(request: Request, principal: Principal):
        return await developer_health(principal, request.app.state.gateway)

    @app.put("/api/v1/developer/tools/policies", tags=["developer"])
    async def put_tool_policies(body: UpdateToolPoliciesBody, principal: Principal, _claims: WriteClaims):
        authorization_service.require(principal, Permission.SYSTEM_TOOL_CONFIG_MANAGE)
        return await update_tool_policies(body.policies)

    @app.put("/api/v1/developer/tools/custom", tags=["developer"])
    async def put_custom_tools(body: UpdateCustomToolsBody, principal: Principal, _claims: WriteClaims):
        authorization_service.require(principal, Permission.SYSTEM_TOOL_CONFIG_MANAGE)
        return await update_custom_tools(body.custom)

    @app.put("/api/v1/developer/models/presets", tags=["developer"])
    async def put_model_presets(body: UpdateModelPresetsBody, principal: Principal, _claims: WriteClaims):
        authorization_service.require(principal, Permission.SYSTEM_MODEL_PROFILE_MANAGE)
        return await update_model_presets(body.presets)

    @app.put("/api/v1/developer/mcp/{name}", tags=["developer"])
    async def put_mcp_server(name: str, body: McpServerBody, principal: Principal, _claims: WriteClaims):
        authorization_service.require(principal, Permission.SYSTEM_TOOL_CONFIG_MANAGE)
        return await upsert_mcp_server(name, body.config)

    @app.delete("/api/v1/developer/mcp/{name}", tags=["developer"])
    async def remove_mcp_server(name: str, principal: Principal, _claims: WriteClaims):
        authorization_service.require(principal, Permission.SYSTEM_TOOL_CONFIG_MANAGE)
        return await delete_mcp_server(name)

    @app.post("/api/v1/developer/mcp/{name}/test", tags=["developer"])
    async def post_mcp_test(name: str, body: McpServerBody, principal: Principal, _claims: WriteClaims):
        authorization_service.require(principal, Permission.SYSTEM_TOOL_CONFIG_MANAGE)
        return await test_mcp_server(name, body.config)

    @app.put("/api/v1/developer/skills/{name}", tags=["developer"])
    async def put_skill(name: str, body: SkillBody, principal: Principal, _claims: WriteClaims):
        authorization_service.require(principal, Permission.SYSTEM_PROMPT_TEMPLATE_MANAGE)
        return await upsert_skill(name, body.content)

    @app.get("/api/v1/developer/skills/{name}", tags=["developer"])
    async def get_skill(name: str, principal: Principal):
        authorization_service.require(principal, Permission.SYSTEM_PROMPT_TEMPLATE_MANAGE)
        return read_skill(name)

    @app.delete("/api/v1/developer/skills/{name}", tags=["developer"])
    async def remove_skill(name: str, principal: Principal, _claims: WriteClaims):
        authorization_service.require(principal, Permission.SYSTEM_PROMPT_TEMPLATE_MANAGE)
        return await delete_skill(name)

    @app.put("/api/v1/developer/worker-profiles/{name}", tags=["developer"])
    async def put_worker_profile(
        name: str, body: WorkerProfileBody, principal: Principal, _claims: WriteClaims
    ):
        authorization_service.require(principal, Permission.SYSTEM_MODEL_PROFILE_MANAGE)
        return await upsert_worker_profile(name, body.profile)

    @app.delete("/api/v1/developer/worker-profiles/{name}", tags=["developer"])
    async def remove_worker_profile(name: str, principal: Principal, _claims: WriteClaims):
        authorization_service.require(principal, Permission.SYSTEM_MODEL_PROFILE_MANAGE)
        return await delete_worker_profile(name)

    @app.put("/api/v1/developer/models/providers/{name}", tags=["developer"])
    async def put_model_provider(
        name: str, body: ModelConfigBody, principal: Principal, _claims: WriteClaims
    ):
        authorization_service.require(principal, Permission.SYSTEM_MODEL_PROFILE_MANAGE)
        return await upsert_model_provider(name, body.config)

    @app.put("/api/v1/developer/models/presets/{name}", tags=["developer"])
    async def put_model_preset(name: str, body: ModelConfigBody, principal: Principal, _claims: WriteClaims):
        authorization_service.require(principal, Permission.SYSTEM_MODEL_PROFILE_MANAGE)
        return await upsert_model_preset(name, body.config)

    @app.put("/api/v1/developer/models/routes/{name}", tags=["developer"])
    async def put_model_route(name: str, body: ModelConfigBody, principal: Principal, _claims: WriteClaims):
        authorization_service.require(principal, Permission.SYSTEM_MODEL_PROFILE_MANAGE)
        return await upsert_model_route(name, body.config)

    @app.put("/api/v1/developer/models/profiles/{name}", tags=["developer"])
    async def put_model_profile(name: str, body: ModelConfigBody, principal: Principal, _claims: WriteClaims):
        authorization_service.require(principal, Permission.SYSTEM_MODEL_PROFILE_MANAGE)
        return await upsert_model_profile(name, body.config)
