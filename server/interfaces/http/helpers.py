from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

from server.infrastructure.config.settings import settings
from server.modules.permissions.service import (
    LastDeveloperForbiddenError,
    UnknownRoleError,
)


def _problem(
    request: Request,
    *,
    status_code: int,
    code: str,
    title: str,
    detail: str | None = None,
    extra: dict[str, Any] | None = None,
) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None)
    body: dict[str, Any] = {
        "type": f"urn:nlp-agent:error:{code}",
        "title": title,
        "status": status_code,
        "code": code,
    }
    if detail:
        body["detail"] = detail
    if request_id:
        body["request_id"] = request_id
    if extra:
        body.update(extra)
    return JSONResponse(body, status_code=status_code, media_type="application/problem+json")


def _is_quota_schema_mismatch(error: OperationalError) -> bool:
    message = str(error).lower()
    return any(
        marker in message for marker in ("unknown column", "no such column", "doesn't exist", "no such table")
    )


def _public_runtime_settings() -> dict[str, Any]:
    from server.runtime.models.factory import get_global_model_factory

    raw = settings._config
    factory = get_global_model_factory()
    models = {
        name: {
            "provider": item.get("provider"),
            "model_id": item.get("model_id"),
            "context_window_tokens": item.get("context_window_tokens"),
            "max_output_tokens": item.get("max_output_tokens"),
            "capabilities": item.get("capabilities", {}),
        }
        for name, item in raw.get("models", {}).items()
    }
    presets = {
        name: {
            "model": item.get("model"),
            "thinking": item.get("thinking", {}),
            "generation": item.get("generation", {}),
        }
        for name, item in raw.get("model_presets", {}).items()
    }
    return {
        "defaults": raw.get("defaults", {}),
        "model_routes": raw.get("model_routes", {}),
        "models": models,
        "model_presets": presets,
        "default_model_profile": factory.config.default_model_profile,
        "model_profiles": factory.public_profiles(),
        "protocol": {
            "http": "/api/v1",
            "websocket": "/ws/v1",
            "version": "1",
        },
    }


def _public_learning_topic(topic: dict[str, Any]) -> dict[str, Any]:
    """Project private knowledge-point settings out of the student catalog."""
    public_topic = {key: value for key, value in topic.items() if key != "knowledge_points"}
    public_topic["knowledge_points"] = [
        {key: value for key, value in point.items() if key != "question_types"}
        for point in topic.get("knowledge_points", [])
        if point.get("status", "enabled") == "enabled"
    ]
    return public_topic


def _rbac_http_error(error: Exception) -> HTTPException:
    """Translate RBAC domain failures into stable API error contracts."""
    if isinstance(error, KeyError):
        return HTTPException(status_code=404, detail="RBAC resource not found")
    if isinstance(error, UnknownRoleError):
        return HTTPException(status_code=400, detail=str(error))
    if isinstance(error, LastDeveloperForbiddenError):
        return HTTPException(status_code=409, detail=str(error))
    if isinstance(error, PermissionError):
        return HTTPException(status_code=403, detail=str(error))
    if isinstance(error, ValueError):
        return HTTPException(status_code=422, detail=str(error))
    raise error


def authorization_session_factory(request: Request):
    factory = getattr(request.app.state.gateway, "authorization_session_factory", None)
    if factory is None:
        raise RuntimeError("RBAC administration requires MySQL persistence")
    return factory
