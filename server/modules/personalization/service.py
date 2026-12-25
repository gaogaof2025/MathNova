"""Leased, post-commit personalization workflow shared by Gateway and Worker."""

import asyncio
import logging
import time
from functools import partial

from sqlalchemy import select, update, func

from server.infrastructure.database.mysql.models import (
    MemoryDocumentModel as Doc,
    TurnModel,
)
from server.modules.learning.emotional_support import strip_attachment_block
from server.runtime.models.usage import UsageAttributionContext, bind_usage_attribution
from . import jobs, changes
from .extractor import extract
from .schemas import policy

logger = logging.getLogger(__name__)


def read(job):
    with jobs.engine().connect() as c:
        if job.kind == "legacy":
            return c.execute(
                select(Doc.content_json, Doc.revision, Doc.updated_at).where(
                    Doc.id == job.target,
                    Doc.user_id == job.user_id,
                    Doc.workspace_id == job.workspace_id,
                )
            ).first()
        return c.execute(
            select(
                TurnModel.input_text, TurnModel.result_text, TurnModel.conversation_id
            ).where(
                TurnModel.id == job.target,
                TurnModel.user_id == job.user_id,
                TurnModel.workspace_id == job.workspace_id,
                TurnModel.status == "completed",
            )
        ).first()


def apply_turn(items, c, job):
    # Deleting a session while the extractor is running cancels its pending writes.
    if not c.scalar(
        select(TurnModel.id)
        .where(
            TurnModel.id == job.target,
            TurnModel.status == "completed",
            TurnModel.user_id == job.user_id,
            TurnModel.workspace_id == job.workspace_id,
        )
        .with_for_update()
    ):
        return
    changes.structured(c, job, items)
    if any(i.category == "all" for i in items):
        # Honor account-wide erasure of historical free-text records.
        c.execute(
            update(Doc).where(Doc.user_id == job.user_id, Doc.scope == "learning")
            .values(content_json={"status": "forgotten"}, revision=Doc.revision + 1)
        )


def migrate_old(row, items, c, job):
    _, _, updated = row
    verified = []
    for item in items:
        if (
            item.category not in ("preference", "profile")
            or item.action != "save"
            or item.source != "explicit"
        ):
            continue
        match = c.scalar(
            select(TurnModel.input_text)
            .where(
                TurnModel.user_id == job.user_id,
                TurnModel.workspace_id == job.workspace_id,
                TurnModel.status == "completed",
                func.coalesce(TurnModel.reply_route, "study") == "study",
                TurnModel.input_text.contains(item.evidence, autoescape=True),
                TurnModel.created_at <= updated,
            )
            .limit(1)
        )
        if match and item.evidence in strip_attachment_block(match):
            verified.append(item)
    changes.structured(c, job, verified)


async def prepare(job):
    # Complete retired jobs without running their removed implementations.
    if job.kind not in ("turn", "legacy"):
        return None
    row = await asyncio.to_thread(read, job)
    if not row:
        return None
    if job.kind == "legacy":
        doc = row.content_json
        items = (
            await extract(str(doc.get("content", "")), "", legacy=True)
            if doc.get("type") in ("profile", "preference")
            else []
        )
        return partial(migrate_old, row, items)
    items = await extract(strip_attachment_block(row.input_text), row.result_text or "")
    if not items:
        return None
    if any(i.category == "all" for i in items):
        items = [next(i for i in items if i.category == "all")]
    return partial(apply_turn, items)


async def process(job):
    attribution = UsageAttributionContext(
        request_id=f"personalization:{job.id}:{job.attempts}",
        user_id=job.user_id,
        workspace_id=job.workspace_id,
        purpose="other",
    )
    try:
        with bind_usage_attribution(attribution):
            async with asyncio.timeout(170):
                apply = await prepare(job)
        await asyncio.to_thread(jobs.finish, job, apply)
    except Exception as exc:
        logger.warning(
            "Personalization job %s attempt %s failed (%s)",
            job.id,
            job.attempts,
            type(exc).__name__,
        )
        await asyncio.to_thread(jobs.finish, job, error=exc)


async def run(redis=None):
    next_relay = 0
    while policy.enabled:
        try:
            if time.monotonic() >= next_relay:
                try:
                    await asyncio.to_thread(jobs.relay_completed_turns)
                    next_relay = time.monotonic() + 1
                except Exception as exc:
                    logger.warning("Teaching job relay unavailable (%s)", type(exc).__name__)
                    next_relay = time.monotonic() + 5
            job = await asyncio.to_thread(jobs.claim)
            if job:
                await process(job)
            else:
                await asyncio.sleep(1)
        except Exception as exc:
            logger.warning(
                "Personalization worker unavailable (%s)", type(exc).__name__
            )
            await asyncio.sleep(5)
