"""Workspace management module.

Provides workspace CRUD operations and membership management,
integrated with the existing RBAC infrastructure.
"""

from server.modules.workspaces.service import WorkspaceService, WorkspaceServiceError
from server.modules.workspaces.schemas import (
    WorkspaceCreate,
    WorkspaceResponse,
    WorkspaceMemberAdd,
)

__all__ = [
    "WorkspaceService",
    "WorkspaceServiceError",
    "WorkspaceCreate",
    "WorkspaceResponse",
    "WorkspaceMemberAdd",
]
