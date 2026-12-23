"""Leased, post-commit personalization workflow shared by Gateway and Worker."""

import asyncio
import logging
import time
from types import SimpleNamespace
from functools import partial

from sqlalchemy import select, update, func

from server.infrastructure.database.mysql.models import (
    MemoryDocumentModel as Doc,
    UserModel,
    TurnModel,
)
from server.modules.learning.emotional_support import strip_attachment_block
from server.modules.memory import learning, reflection, retrieval
from server.modules.memory.forgetting import active
from server.runtime.models.usage import UsageAttributionContext, bind_usage_attribution
from . import jobs, changes
from .extractor import extract
from .schemas import policy

logger = logging.getLogger(__name__)


def read(job):
    with jobs.engine().connect() as c:
        if job.kind in ("index", "legacy"):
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


def snapshot(scope):
    with jobs.engine().connect() as c:
        return learning.documents(c, scope)


def apply_turn(items, decisions, c, job):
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
    records = learning.documents(c, job, lock=True)
    if any(i.category == "all" for i in items):
        # Account-wide erasure uses each original workspace for the index outbox.
        targets = c.execute(
            select(Doc.workspace_id, Doc.id, Doc.revision)
            .where(Doc.user_id == job.user_id, Doc.scope == "learning")
            .with_for_update()
        ).all()
        for scope in targets:
            c.execute(
                update(Doc)
                .where(Doc.id == scope.id, Doc.user_id == job.user_id)
                .values(
                    content_json={"status": "forgotten"}, revision=scope.revision + 1
                )
            )
            jobs.enqueue(
                c,
                SimpleNamespace(user_id=job.user_id, workspace_id=scope.workspace_id),
                "index",
                scope.id,
                scope.revision + 1,
            )
        return
    recorded = set()
    for item, (action, mid) in decisions:
        changed = learning.store(c, job, records, item, action, mid)
        if changed and changed not in recorded:
            recorded.add(changed)
            changes.record(
                c, job, changed, item, "forgotten" if action == "forget" else action
            )
    learning.maintain(c, job, records)
    if reflection.group(records):
        jobs.enqueue(c, job, "reflect", job.target, job.id)


def migrate_old(row, items, c, job):
    doc, _, updated = row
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
    if doc.get("type") in ("profile", "preference") or not doc.get("content"):
        return
    records = learning.documents(c, job, lock=True)
    content = str(doc["content"])[:500]
    if not any(d["content"] == content for d in records.values()):
        learning.save(
            c,
            job,
            records,
            dict(
                status="active",
                content=content,
                category=doc.get("type", "experience"),
                confirmed_at=updated.timestamp(),
                importance=0.5,
                legacy_id=job.target,
            ),
        )
        learning.maintain(c, job, records)


def apply_insights(before, ids, insights, c, job):
    records = learning.documents(c, job, lock=True)
    if any(
        not active(records.get(i, {}))
        or records[i]["revision"] != before[i]["revision"]
        or records[i].get("reflected_at")
        for i in ids
    ):
        return
    for mid in ids:
        c.execute(
            update(Doc)
            .where(*learning.scope_filter(job), Doc.id == mid)
            .values(content_json={**records[mid], "reflected_at": time.time()})
        )
    for content, sources in insights:
        if not any(
            learning.normalize(d["content"]) == learning.normalize(content)
            for d in records.values()
        ):
            learning.save(
                c,
                job,
                records,
                dict(
                    status="active",
                    category="insight",
                    content=content,
                    source_ids=sources,
                    confirmed_at=time.time(),
                    importance=0.75,
                ),
            )
    learning.maintain(c, job, records)


async def prepare(job):
    if job.kind == "reflect":
        records = await asyncio.to_thread(snapshot, job)
        ids = reflection.group(records)
        insights = await reflection.reflect(records, ids) if ids else []
        return partial(apply_insights, records, ids, insights)
    row = await asyncio.to_thread(read, job)
    if not row:
        return None
    if job.kind == "index":
        await asyncio.to_thread(
            retrieval.sync, job, job.target, row.revision, row.content_json
        )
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
        return partial(apply_turn, [next(i for i in items if i.category == "all")], [])
    records = await asyncio.to_thread(snapshot, job)
    decisions = []
    for item in items:
        if item.category not in ("all", "profile", "preference"):
            decisions.append((item, await learning.decide(job, item, records)))
    return partial(apply_turn, items, decisions)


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


def sweep():
    """Queue time-based reflection and expire dated goals, even without a new turn."""
    with jobs.engine().connect() as c:
        scopes = c.execute(
            select(Doc.user_id, Doc.workspace_id)
            .where(
                Doc.scope == "learning",
                Doc.content_json["status"].as_string() == "active",
            )
            .distinct()
        ).all()
    for scope in scopes:
        with jobs.engine().begin() as c:
            if not c.scalar(
                select(UserModel.id)
                .where(UserModel.id == scope.user_id)
                .with_for_update()
            ):
                continue
            records = learning.documents(c, scope, lock=True)
            learning.maintain(c, scope, records)
            ids = reflection.group(records)
            if ids:
                jobs.enqueue(c, scope, "reflect", ids[0], int(time.time() / 86400))


async def run(redis=None):
    next_sweep = 0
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
            if time.monotonic() >= next_sweep:
                next_sweep = time.monotonic() + 3600
                leader = True
                if redis is not None:
                    try:
                        leader = await redis.set(
                            "mathnova:personalization:sweep", "1", nx=True, ex=3500
                        )
                    except Exception:
                        pass  # MySQL uniqueness and leases also protect local deployments.
                if leader:
                    await asyncio.to_thread(sweep)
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
