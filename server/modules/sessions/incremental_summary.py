"""Durable, per-conversation summary of completed turns outside the latest five."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from weakref import WeakValueDictionary

from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import and_, func, or_, select

from server.runtime.models.task_temperature import task_temperature
from server.runtime.context.conversation import ConversationHistory, ConversationTurn, RECENT_TURN_LIMIT, SUMMARY_MAX_CHARS
from server.infrastructure.observability.tracing import bind_trace
from server.runtime.models.factory import get_global_model_factory
from server.runtime.models.usage import UsageAttributionContext, bind_usage_attribution
from server.runtime.prompts import global_prompt_runtime
from server.modules.sessions.context import SessionContext
from server.infrastructure.database.mysql.models import ConversationContextSummaryModel, ConversationModel, TurnModel
from server.infrastructure.logging.logger import get_logger


logger = get_logger("nlp_agent.incremental_summary")
BATCH_SIZE = 5


@dataclass(frozen=True)
class SummaryBatch:
    summary: str
    version: int
    recent: tuple[ConversationTurn, ...]
    pending: tuple[ConversationTurn, ...]


def _as_turn(row: TurnModel) -> ConversationTurn:
    return ConversationTurn(turn_id=row.id, created_at=row.created_at, user_text=row.input_text,
                            assistant_text=row.result_text or "", route=row.reply_route or "study")


class ConversationSummaryStore:
    def __init__(self, session_factory):
        self.sessions = session_factory

    @staticmethod
    def _owner(context: SessionContext):
        return (ConversationModel.id == context.session_id,
                ConversationModel.owner_user_id == context.user_id,
                ConversationModel.workspace_id == context.workspace_id,
                ConversationModel.status == "active")

    async def load(self, context: SessionContext, *, all_pending: bool = False) -> SummaryBatch:
        async with self.sessions() as session:
            exists = await session.scalar(select(ConversationModel.id).where(*self._owner(context)))
            if exists is None:
                return SummaryBatch("", 0, (), ())
            saved = await session.get(ConversationContextSummaryModel, context.session_id)
            query = select(TurnModel).where(
                TurnModel.conversation_id == context.session_id,
                TurnModel.user_id == context.user_id, TurnModel.workspace_id == context.workspace_id,
                TurnModel.status == "completed",
            )
            rows = list((await session.scalars(query.order_by(TurnModel.created_at.desc(), TurnModel.id.desc()).limit(RECENT_TURN_LIMIT))).all())
            recent = tuple(_as_turn(row) for row in reversed(rows))
            pending = ()
            if len(rows) == RECENT_TURN_LIMIT:
                oldest = rows[-1]
                query = query.where(or_(TurnModel.created_at < oldest.created_at,
                                       and_(TurnModel.created_at == oldest.created_at, TurnModel.id < oldest.id)))
                if saved is not None:
                    query = query.where(or_(TurnModel.created_at > saved.through_created_at,
                                           and_(TurnModel.created_at == saved.through_created_at, TurnModel.id > saved.through_turn_id)))
                query = query.order_by(TurnModel.created_at, TurnModel.id)
                if not all_pending:
                    query = query.limit(BATCH_SIZE)
                pending = tuple(_as_turn(row) for row in (await session.scalars(query)).all())
            return SummaryBatch(saved.summary if saved else "", saved.version if saved else 0, recent, pending)

    async def commit(self, context: SessionContext, *, version: int, summary: str, through: ConversationTurn) -> bool:
        if not 0 < len(summary) <= SUMMARY_MAX_CHARS:
            raise ValueError("Invalid summary length")
        async with self.sessions.begin() as session:
            # Lock the owning conversation before updating, including the first insert.
            exists = await session.scalar(select(ConversationModel.id).where(*self._owner(context)).with_for_update())
            if exists is None:
                return False
            saved = await session.get(ConversationContextSummaryModel, context.session_id, with_for_update=True)
            if (saved.version if saved else 0) != version:
                return False
            if saved is not None and (through.created_at, through.turn_id) <= (saved.through_created_at, saved.through_turn_id):
                return False
            if saved is None:
                saved = ConversationContextSummaryModel(conversation_id=context.session_id)
                session.add(saved)
            saved.summary = summary
            saved.through_turn_id = through.turn_id
            saved.through_created_at = through.created_at
            saved.version = version + 1
            saved.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
            return True

    async def due_contexts(self) -> list[SessionContext]:
        # The sixth newest completed turn is the newest turn eligible for compaction.
        ranked = select(TurnModel.conversation_id, TurnModel.id, TurnModel.created_at,
                        func.row_number().over(partition_by=TurnModel.conversation_id,
                                               order_by=(TurnModel.created_at.desc(), TurnModel.id.desc())).label("rank"))\
            .where(TurnModel.status == "completed").subquery()
        saved = ConversationContextSummaryModel
        async with self.sessions() as session:
            rows = (await session.scalars(select(ConversationModel)
                .join(ranked, ranked.c.conversation_id == ConversationModel.id)
                .outerjoin(saved, saved.conversation_id == ConversationModel.id)
                .where(ConversationModel.status == "active", ranked.c.rank == RECENT_TURN_LIMIT + 1,
                       or_(saved.conversation_id.is_(None), ranked.c.created_at > saved.through_created_at,
                           and_(ranked.c.created_at == saved.through_created_at, ranked.c.id > saved.through_turn_id)))
                .order_by(ranked.c.created_at).limit(25))).all()
            return [SessionContext(session_id=row.id, user_id=row.owner_user_id,
                                   workspace_id=row.workspace_id, channel=row.channel) for row in rows]


async def generate_summary(context: SessionContext, batch: SummaryBatch) -> str:
    prompt = global_prompt_runtime.render("compression.incremental_summary", previous_summary=batch.summary or "无",
                                          new_dialogue=json.dumps([turn.reference_data() for turn in batch.pending], ensure_ascii=False))
    attribution = UsageAttributionContext(request_id=f"context-summary:{context.session_id}:{batch.version + 1}",
                                         user_id=context.user_id, workspace_id=context.workspace_id,
                                         conversation_id=context.session_id, turn_id=None, purpose="other")
    model = get_global_model_factory().build_preset("conversation-summary", thinking_enabled=False)
    messages = [SystemMessage(content="你只做当前会话的增量摘要，严格遵守长度要求。"), HumanMessage(content=prompt)]
    with bind_trace(None), bind_usage_attribution(attribution):
        for attempt in range(2):
            async with asyncio.timeout(15):
                response = await model.ainvoke(messages, temperature=task_temperature("conversation_summary"), max_tokens=512,
                                               config={"metadata": {"compression_internal": True, "model_role": "compression"}})
            summary = response.content.strip() if isinstance(response.content, str) else ""
            if 0 < len(summary) <= SUMMARY_MAX_CHARS:
                return summary
            messages = [*messages[:2], HumanMessage(content="上次摘要超长或为空，请重新压缩为1到199个字符并保留关键事实。")]
    raise ValueError("Summary did not meet the 199-character limit")


class ConversationSummaryService:
    """One writer per session in the single-process gateway; CAS fences durable writes."""

    def __init__(self, store: ConversationSummaryStore, generator=generate_summary):
        self.store = store
        self.generator = generator
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        self._jobs: dict[str, asyncio.Task] = {}
        self._retry_after: dict[str, float] = {}
        self._sweeper: asyncio.Task | None = None
        self._model_slots = asyncio.Semaphore(2)

    async def window(self, context: SessionContext) -> ConversationHistory:
        key = context.storage_key
        async with self._locks.setdefault(key, asyncio.Lock()):
            while True:
                batch = await self.store.load(context)
                if not batch.pending:
                    self._retry_after.pop(key, None)
                    return ConversationHistory(summary=batch.summary, recent_history=batch.recent)
                if time.monotonic() < self._retry_after.get(key, 0):
                    break
                try:
                    async with self._model_slots:
                        summary = await self.generator(context, batch)
                    if not await self.store.commit(context, version=batch.version, summary=summary, through=batch.pending[-1]):
                        continue
                except Exception as error:
                    self._retry_after[key] = time.monotonic() + 30
                    logger.warning("incremental_summary_pending", error_type=type(error).__name__)
                    break
            # Uncommitted data remains available, and the durable cursor never advances on failure.
            batch = await self.store.load(context, all_pending=True)
            return ConversationHistory(summary=batch.summary, recent_history=batch.recent, pending_history=batch.pending)

    def schedule(self, context: SessionContext) -> None:
        key = context.storage_key
        if key in self._jobs or time.monotonic() < self._retry_after.get(key, 0):
            return

        async def execute():
            try:
                await self.window(context)
            except Exception as error:
                logger.warning("incremental_summary_background_failed", error_type=type(error).__name__)
            finally:
                self._jobs.pop(key, None)

        self._jobs[key] = asyncio.create_task(execute(), name=f"incremental-summary:{context.session_id}")

    async def _sweep(self):
        while True:
            try:
                for context in await self.store.due_contexts():
                    self.schedule(context)
            except Exception as error:
                logger.warning("incremental_summary_sweep_failed", error_type=type(error).__name__)
            await asyncio.sleep(30)

    def start(self):
        self._sweeper = asyncio.create_task(self._sweep(), name="incremental-summary-sweep")

    async def close(self):
        tasks = [*self._jobs.values()]
        if self._sweeper is not None:
            tasks.append(self._sweeper)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
