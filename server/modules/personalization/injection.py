"""Build a transient, per-turn reference and count only retained messages."""

import asyncio
import json
import logging
from dataclasses import dataclass
from contextvars import ContextVar
from contextlib import contextmanager

from langchain_core.messages import SystemMessage
from sqlalchemy import text
from server.modules.memory import learning, retrieval
from server.modules.memory.forgetting import active
from server.modules.memory.recall_gate import query_for
from server.modules.preferences import repository as prefs
from server.modules.preferences.service import teaching_defaults
from server.modules.student_profile import repository as profiles
from server.modules.student_profile.service import stage
from server.modules.learning.emotional_support import strip_attachment_block
from server.runtime.prompts import global_prompt_runtime
from .jobs import engine
from .schemas import policy

logger = logging.getLogger(__name__)
_current = ContextVar("teaching_reference", default=None)


@dataclass
class Reference:
    scope: object
    turn: str
    message: SystemMessage
    versions: dict
    counted: bool = False


@contextmanager
def bind(reference):
    token = _current.set(reference)
    try:
        yield
    finally:
        _current.reset(token)


def current(scope, turn):
    ref = _current.get()
    if ref and ref.turn == turn and ref.scope.storage_key == scope.storage_key:
        return ref
    return None


def load(scope, mode):
    with engine().connect() as c:
        profile = profiles.load(c, scope.user_id)
        facts = {
            r["field"]: r["value"] for r in profile.values() if r["status"] == "active"
        }
        if (
            facts.get("grade")
            and profile.get("education_stage:always", {}).get("status") != "forgotten"
        ):
            facts.setdefault("education_stage", stage(facts["grade"]))
        preferences = teaching_defaults(prefs.load(c, scope.user_id), mode)
        records = learning.documents(c, scope)
        mastery = c.execute(
            text("""SELECT concept,status,TIMESTAMPDIFF(SECOND,'1970-01-01',completed_at) AS stamp FROM (
           SELECT m.concept,m.status,t.completed_at,ROW_NUMBER() OVER(PARTITION BY m.concept ORDER BY t.completed_at DESC,t.id DESC) AS rn
           FROM nlp_student_concept_mastery m JOIN nlp_turns t ON t.id=m.turn_id
           WHERE t.user_id=:u AND t.workspace_id=:w AND t.status='completed' AND COALESCE(t.reply_route,'study')='study'
           ) ranked WHERE rn=1 ORDER BY completed_at DESC LIMIT 30"""),
            dict(u=scope.user_id, w=scope.workspace_id),
        ).all()
        for mid, d in records.items():
            if d["category"] in ("learning_difficulty", "common_error") and any(
                status == "mastered"
                and concept in d["content"]
                and stamp is not None
                and float(stamp) > d["confirmed_at"]
                for concept, status, stamp in mastery
            ):
                d["status"] = "superseded"
        records = {
            i: d
            for i, d in records.items()
            if active(d)
            and all(active(records.get(src, {})) for src in d.get("source_ids", []))
        }
        return {
            "profile": facts,
            "preferences": preferences,
            "recent_mastery": {r.concept: r.status for r in mastery[:8]},
        }, records


async def build(scope, turn, question, mode, history=None):
    if (
        not policy.enabled
        or scope.user_id == "local"
        or scope.agent_id != "coordinator"
    ):
        return None
    try:
        payload, records = await asyncio.wait_for(
            asyncio.to_thread(load, scope, mode), 1.5
        )
        selected = []
        if records:
            try:
                recent = (
                    [
                        strip_attachment_block(t.user_text)[:200]
                        for t in history.recent_history[-2:]
                        if t.route == "study"
                    ]
                    if history
                    else []
                )
                query = await query_for(strip_attachment_block(question), recent)
                if query:
                    matches = await asyncio.wait_for(
                        asyncio.to_thread(
                            retrieval.similar,
                            scope,
                            query,
                            records,
                            policy.similarity_threshold,
                            policy.retrieval_candidates,
                        ),
                        2.5,
                    )
                    selected = retrieval.ranked(records, matches, policy.top_k)
                    # Recheck status and version after the model and vector I/O.
                    payload, latest = await asyncio.wait_for(
                        asyncio.to_thread(load, scope, mode), 1.5
                    )
                    selected = [
                        i
                        for i in selected
                        if latest.get(i, {}).get("revision") == records[i]["revision"]
                    ]
            except Exception as exc:
                selected = []
                logger.info("Memory recall skipped (%s)", type(exc).__name__)
        payload["learning_memories"] = [records[i]["content"] for i in selected]
        content = global_prompt_runtime.render(
            "personalization.inject", context=json.dumps(payload, ensure_ascii=False)
        )
        message = SystemMessage(
            content=content,
            additional_kwargs={
                "transient": True,
                "personalization": True,
                "internal_context": True,
            },
        )
        return Reference(
            scope, turn, message, {i: records[i]["revision"] for i in selected}
        )
    except Exception as exc:
        logger.warning("Teaching reference unavailable (%s)", type(exc).__name__)
        return None


async def count(ref):
    if ref.counted or not ref.versions:
        return

    def increment():
        with engine().begin() as c:
            learning.mark_used(c, ref.scope, ref.turn, ref.versions)

    try:
        await asyncio.wait_for(asyncio.to_thread(increment), 0.5)
        ref.counted = True
    except Exception as exc:
        logger.info("Memory usage update skipped (%s)", type(exc).__name__)
