# 文件职责：统一构造 BackendGateway 实例供宿主调用。
"""Composition boundary for embedding the single-owner Backend Gateway."""

from server.application.gateway.service import BackendGateway


# 构造网关实例。
def create_backend_gateway() -> BackendGateway:
    """Create an unstarted Gateway; the host must call start/close in its lifespan."""
    return BackendGateway()
