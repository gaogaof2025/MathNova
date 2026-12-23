from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from server.infrastructure.database.mysql.models import UserModel


def personal_workspace_slug(user: UserModel) -> str:
    # Long IDs exceed the 64-character slug column after adding the prefix.
    if len(user.username) > 59:
        return f"user-{user.id}"
    return f"user-{user.username}"


async def username_taken(session: AsyncSession, username: str) -> bool:
    # Include soft-deleted accounts whose IDs are still reserved.
    query = select(UserModel.id).where(UserModel.username_lower == username.lower())
    return await session.scalar(query) is not None


def is_username_conflict(error: IntegrityError) -> bool:
    # Concurrent requests can both pass the read before the unique index wins.
    message = str(error.orig).lower()
    return ("duplicate entry" in message or "unique constraint" in message) and any(
        key in message for key in ("username", "workspaces_slug", "workspaces.slug")
    )
