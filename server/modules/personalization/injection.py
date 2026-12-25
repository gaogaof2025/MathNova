"""Build a transient teaching reference using the latest matching session summary."""

import asyncio
import json
import logging
from dataclasses import dataclass
from contextvars import ContextVar
from contextlib import contextmanager

from langchain_core.messages import SystemMessage
from sqlalchemy import text
from . import summary_retrieval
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
        mastery = c.execute(
            text("""SELECT concept,status,completed_at FROM (
           SELECT m.concept,m.status,t.completed_at,ROW_NUMBER() OVER(PARTITION BY m.concept ORDER BY t.completed_at DESC,t.id DESC) AS rn
           FROM nlp_student_concept_mastery m JOIN nlp_turns t ON t.id=m.turn_id
           WHERE t.user_id=:u AND t.workspace_id=:w AND t.status='completed' AND COALESCE(t.reply_route,'study')='study'
           ) ranked WHERE rn=1 ORDER BY completed_at DESC LIMIT 30"""),
            dict(u=scope.user_id, w=scope.workspace_id),
        ).all()
        summaries = {
            row.conversation_id: {"content": row.summary, "revision": row.version}
            for row in c.execute(text("""
                SELECT s.conversation_id, s.summary, s.version
                FROM nlp_conversation_context_summaries s
                JOIN nlp_conversations v ON v.id=s.conversation_id
                WHERE v.owner_user_id=:u AND v.workspace_id=:w AND v.status='active'
                  AND v.id<>:current AND CHAR_LENGTH(TRIM(s.summary))>0
            """), dict(u=scope.user_id, w=scope.workspace_id, current=scope.session_id))
        }
        return {
            "profile": facts,
            "preferences": preferences,
            "recent_mastery": {r.concept: r.status for r in mastery[:8]},
        }, summaries


async def build(scope, turn, question, mode, history=None):
    if (
        not policy.enabled
        or scope.user_id == "local"
        or scope.agent_id != "coordinator"
    ):
        return None
    try:
        payload, summaries = await asyncio.wait_for(
            asyncio.to_thread(load, scope, mode), 1.5
        )
        selected = None
        if summaries:
            try:
                candidate = await asyncio.wait_for(
                    asyncio.to_thread(
                        summary_retrieval.best, scope, strip_attachment_block(question),
                        summaries, policy.summary_similarity_threshold,
                    ),
                    2.5,
                )
                if candidate is not None:
                    # Confirm the latest version and authorization before injecting.
                    payload, latest = await asyncio.wait_for(
                        asyncio.to_thread(load, scope, mode), 0.8
                    )
                    if latest.get(candidate) == summaries[candidate]:
                        selected = latest[candidate]["content"]
            except Exception as exc:
                logger.info("Session summary recall skipped (%s)", type(exc).__name__)
        payload["related_session_summary"] = selected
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
        return Reference(scope, turn, message)
    except Exception as exc:
        logger.warning("Teaching reference unavailable (%s)", type(exc).__name__)
        return None
