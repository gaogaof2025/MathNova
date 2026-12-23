"""Authoritative learning documents and their lifecycle transitions."""

import time
import uuid
import re
import asyncio
from types import SimpleNamespace

from sqlalchemy import select, update, func
from server.infrastructure.database.mysql.models import (
    MemoryDocumentModel as Doc,
    MemoryRecallModel,
    TurnModel,
)
from sqlalchemy.dialects.mysql import insert
from server.modules.personalization.jobs import enqueue
from server.modules.personalization.schemas import policy
from server.modules.personalization.extractor import ask
from .forgetting import active, retirements
from .retrieval import similar


def scope_filter(scope):
    return (
        Doc.user_id == scope.user_id,
        Doc.workspace_id == scope.workspace_id,
        Doc.scope == "learning",
    )


def documents(c, scope, *, lock=False):
    query = select(Doc.id, Doc.revision, Doc.content_json).where(
        *scope_filter(scope), Doc.content_json["status"].as_string() == "active"
    )
    if lock:
        query = query.with_for_update()
    return {
        mid: dict(data, revision=revision) for mid, revision, data in c.execute(query)
    }


def normalize(content):
    return re.sub(r"[\s，。！,.!]+", "", content).casefold()


async def decide(scope, item, records):
    forget = item.action == "forget"
    exact = next(
        (
            mid
            for mid, d in records.items()
            if active(d) and normalize(d["content"]) == normalize(item.content)
        ),
        None,
    )
    if exact:
        return ("forget" if forget else "merge", exact)
    matches = await asyncio.to_thread(
        similar,
        scope,
        item.content,
        records,
        policy.similarity_threshold if forget else policy.merge_threshold,
        policy.merge_candidates,
    )
    if not matches:
        return ("skip" if forget else "add", None)
    old = {mid: records[mid]["content"] for mid, _ in matches}
    response = await ask(
        "merge",
        {"candidate": item.model_dump(mode="json"), "old": old},
        policy.merge_tokens,
    )
    action, mid = response.get("action"), response.get("id")
    if not forget and action == "add":
        return "add", None
    if mid in old and action in (("forget",) if forget else ("merge", "replace")):
        return action, mid
    return "skip", None


def save(c, scope, records, data, mid=None):
    data = dict(data)
    revision = data.pop("revision", 0) + 1
    if mid:
        c.execute(
            update(Doc)
            .where(*scope_filter(scope), Doc.id == mid)
            .values(content_json=data, revision=revision)
        )
    else:
        mid = str(uuid.uuid4())
        c.execute(
            Doc.__table__.insert().values(
                id=mid,
                user_id=scope.user_id,
                workspace_id=scope.workspace_id,
                scope="learning",
                document_key=mid,
                content_json=data,
                revision=revision,
            )
        )
    records[mid] = dict(data, revision=revision)
    enqueue(c, scope, "index", mid, revision)
    return mid


def retire(c, scope, records, mid, status):
    d = records[mid]
    if d.get("status") != "active":
        return
    if status == "forgotten":
        d = {"revision": d["revision"]}
    save(c, scope, records, dict(d, status=status), mid)
    for child, data in list(records.items()):
        if mid in data.get("source_ids", []):
            retire(
                c,
                scope,
                records,
                child,
                "forgotten" if status == "forgotten" else "superseded",
            )


def store(c, scope, records, item, action, mid):
    if action == "skip":
        return
    if mid and (mid not in records or not active(records[mid])):
        return
    if action == "forget":
        retire(c, scope, records, mid, "forgotten")
        return mid
    if action == "replace":
        retire(c, scope, records, mid, "superseded")
        mid = None
    if not mid:
        mid = next(
            (
                i
                for i, d in records.items()
                if active(d) and normalize(d["content"]) == normalize(item.content)
            ),
            None,
        )
    prior = records.get(mid, {})
    data = dict(
        prior,
        category=item.category,
        content=item.content,
        status="active",
        importance=item.importance,
        confirmed_at=time.time(),
        evidence_count=prior.get("evidence_count", 0) + 1,
        deadline=item.deadline.isoformat() if item.deadline else prior.get("deadline"),
    )
    return save(c, scope, records, data, mid)


def maintain(c, scope, records):
    # Retention is per student. Retrieval, merging and reflection stay workspace-private.
    for mid, status in retirements(records, policy.capacity).items():
        retire(c, scope, records, mid, status)
    other = c.execute(
        select(Doc.id, Doc.workspace_id, Doc.revision, Doc.content_json).where(
            Doc.user_id == scope.user_id,
            Doc.workspace_id != scope.workspace_id,
            Doc.scope == "learning",
            Doc.content_json["status"].as_string() == "active",
        )
    ).all()
    if len(other) + len(records) <= policy.capacity:
        return
    by_space = {scope.workspace_id: records}
    for mid, workspace, version, data in other:
        by_space.setdefault(workspace, {})[mid] = dict(data, revision=version)
    combined = {mid: d for docs in by_space.values() for mid, d in docs.items()}
    evicted = retirements(combined, policy.capacity)
    for workspace, docs in by_space.items():
        owner = SimpleNamespace(user_id=scope.user_id, workspace_id=workspace)
        for mid in docs.keys() & evicted.keys():
            retire(c, owner, docs, mid, evicted[mid])


def mark_used(c, scope, turn, versions):
    if not c.scalar(
        select(TurnModel.id)
        .where(
            TurnModel.id == turn,
            TurnModel.user_id == scope.user_id,
            TurnModel.workspace_id == scope.workspace_id,
            TurnModel.conversation_id == scope.session_id,
        )
        .with_for_update()
    ):
        return
    for mid, revision in sorted(versions.items()):
        if c.scalar(
            select(MemoryRecallModel.turn_id).where(
                MemoryRecallModel.turn_id == turn, MemoryRecallModel.memory_id == mid
            )
        ):
            continue
        changed = c.execute(
            update(Doc)
            .where(
                *scope_filter(scope),
                Doc.id == mid,
                Doc.revision == revision,
                Doc.content_json["status"].as_string() == "active",
            )
            .values(
                content_json=func.json_set(
                    Doc.content_json,
                    "$.access_count",
                    func.coalesce(Doc.content_json["access_count"].as_integer(), 0) + 1,
                )
            )
        )
        if changed.rowcount:
            c.execute(insert(MemoryRecallModel).values(turn_id=turn, memory_id=mid))
