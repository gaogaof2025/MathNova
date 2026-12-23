"""Authorization helpers shared by read and write developer routes."""

from server.modules.permissions.identity import AuthenticatedPrincipal
from server.modules.permissions.authorization import Permission, authorization_service


def require_admin(principal: AuthenticatedPrincipal) -> None:
    """Compatibility name for the system RBAC management capability.

    Existing routes retain this helper while the public role changes from the
    old ``admin`` claim to the design's ``developer`` role.
    """

    authorization_service.require(principal, Permission.SYSTEM_ROLE_MANAGE)
