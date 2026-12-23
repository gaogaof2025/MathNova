"""User management module.

Provides user CRUD operations and profile management,
integrated with the existing RBAC infrastructure.
"""

from server.modules.users.service import (
    UserAlreadyExistsError,
    UserService,
    UserServiceError,
)
from server.modules.users.schemas import (
    UserCreate,
    UserUpdate,
    UserResponse,
    UserListResponse,
)

__all__ = [
    "UserService",
    "UserServiceError",
    "UserAlreadyExistsError",
    "UserCreate",
    "UserUpdate",
    "UserResponse",
    "UserListResponse",
]
