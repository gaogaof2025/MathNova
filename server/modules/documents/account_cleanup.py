"""Bridge committed MySQL account deletions to the PostgreSQL document registry."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import select

from server.infrastructure.database.mysql.models import OutboxMessageModel


logger = logging.getLogger(__name__)
_TOPIC = "study_documents.delete_owner"
# The Redis relay only consumes pending/retry. This delivery goes directly to PostgreSQL.
_STATUS = "document_cleanup"


def enqueue_account_cleanup(session, user_id: str) -> None:
    session.add(OutboxMessageModel(id=str(uuid4()), topic=_TOPIC, status=_STATUS,
                                   payload_json={"owner_user_id": user_id}))


async def drain_account_cleanup(session_factory, repository) -> None:
    for _ in range(8):
        async with session_factory() as session, session.begin():
            now = datetime.now(timezone.utc)
            row = await session.scalar(
                select(OutboxMessageModel)
                .where(OutboxMessageModel.topic == _TOPIC, OutboxMessageModel.status == _STATUS,
                       OutboxMessageModel.available_at <= now)
                .order_by(OutboxMessageModel.available_at, OutboxMessageModel.id)
                .limit(1).with_for_update(skip_locked=True)
            )
            if row is None:
                return
            try:
                await asyncio.to_thread(repository.delete_owner, row.payload_json["owner_user_id"])
            except Exception as error:
                row.attempts += 1
                row.available_at = now + timedelta(seconds=min(3600, 5 * 2 ** min(row.attempts, 10)))
                logger.warning("Document account cleanup will retry (%s)", type(error).__name__)
            else:
                await session.delete(row)
