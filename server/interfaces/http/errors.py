from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError

from server.application.gateway.contracts import (
    EmotionalSafetyNotice,
    GatewayNotStartedError,
    ResourceNotFoundError,
    TurnConflictError,
)
from server.interfaces.http.developer_runtime import DeveloperConfigurationError
from server.interfaces.http.helpers import _problem
from server.modules.auth.sessions import (
    AuthenticationError,
    CsrfRejectedError,
    OriginRejectedError,
)
from server.modules.permissions.identity import AccessDeniedError
from server.runtime.security.input_guard import InputBlocked
from server.modules.permissions.service import ClassroomNotFoundError
from server.modules.quota.errors import QuotaRejectedError
from server.modules.storage.quota import StorageQuotaExceeded


def register_errors(app: FastAPI):
    @app.exception_handler(AuthenticationError)
    async def authentication_error(request: Request, _error: AuthenticationError):
        return _problem(
            request,
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="authentication_required",
            title="账号或密码错误" if request.url.path == "/api/v1/auth/login" else "Authentication required",
        )

    @app.exception_handler(OriginRejectedError)
    async def origin_error(request: Request, _error: OriginRejectedError):
        return _problem(
            request,
            status_code=status.HTTP_403_FORBIDDEN,
            code="origin_rejected",
            title="Origin rejected",
        )

    @app.exception_handler(CsrfRejectedError)
    async def csrf_error(request: Request, _error: CsrfRejectedError):
        return _problem(
            request,
            status_code=status.HTTP_403_FORBIDDEN,
            code="csrf_rejected",
            title="CSRF validation failed",
        )

    @app.exception_handler(AccessDeniedError)
    async def access_error(request: Request, _error: AccessDeniedError):
        return _problem(
            request,
            status_code=status.HTTP_403_FORBIDDEN,
            code="forbidden",
            title="Access forbidden",
        )

    @app.exception_handler(InputBlocked)
    async def security_error(request: Request, error: InputBlocked):
        return _problem(request, status_code=400, code="security_rejected", title=str(error))

    @app.exception_handler(PermissionError)
    async def permission_error(request: Request, _error: PermissionError):
        return _problem(
            request,
            status_code=status.HTTP_403_FORBIDDEN,
            code="forbidden",
            title="Access forbidden",
        )

    @app.exception_handler(ClassroomNotFoundError)
    @app.exception_handler(ResourceNotFoundError)
    @app.exception_handler(FileNotFoundError)
    async def not_found_error(request: Request, _error: Exception):
        return _problem(
            request,
            status_code=status.HTTP_404_NOT_FOUND,
            code="not_found",
            title="Resource not found",
        )

    @app.exception_handler(TurnConflictError)
    async def conflict_error(request: Request, error: TurnConflictError):
        if isinstance(error, EmotionalSafetyNotice):
            return _problem(
                request,
                status_code=status.HTTP_409_CONFLICT,
                code="emotion_safety_notice",
                title="请先照顾好自己",
                detail=str(error),
            )
        return _problem(
            request,
            status_code=status.HTTP_409_CONFLICT,
            code="turn_conflict",
            title="Session already has an active turn",
            detail=str(error),
        )

    @app.exception_handler(GatewayNotStartedError)
    async def gateway_error(request: Request, _error: GatewayNotStartedError):
        return _problem(
            request,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="gateway_unavailable",
            title="Backend Gateway is not ready",
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        return _problem(
            request,
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            code="validation_error",
            title="Request validation failed",
            detail=str(error.errors()),
        )

    @app.exception_handler(DeveloperConfigurationError)
    async def developer_configuration_error(request: Request, error: DeveloperConfigurationError):
        return _problem(
            request,
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            code="developer_configuration_invalid",
            title="Developer configuration is invalid",
            detail=str(error),
        )

    @app.exception_handler(StorageQuotaExceeded)
    async def storage_quota_error(request: Request, error: StorageQuotaExceeded):
        return _problem(
            request,
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            code="storage_quota_exceeded",
            title="Account storage quota exceeded",
            detail=str(error),
        )

    @app.exception_handler(QuotaRejectedError)
    async def quota_rejected_error(request: Request, error: QuotaRejectedError):
        problem = error.problem
        status_code = (
            status.HTTP_403_FORBIDDEN
            if problem.code == "quota_model_not_allowed"
            else status.HTTP_429_TOO_MANY_REQUESTS
        )
        return _problem(
            request,
            status_code=status_code,
            code=problem.code.value,
            title="Quota admission rejected",
            detail=problem.reason,
            extra={
                "remaining_micro": problem.remaining_micro,
                "reset_at": problem.reset_at.isoformat() if problem.reset_at else None,
                "allowed_model_profiles": list(problem.allowed_model_profiles),
                "retryable": problem.retryable,
            },
        )
