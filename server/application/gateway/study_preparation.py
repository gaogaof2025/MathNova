# 文件职责：恢复学习状态、选择主题及模式、准备情绪历史和引导会话，并保存教学快照。
"""Shared per-turn preparation for Gateway and independent workers."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from dataclasses import replace
from typing import Any

from server.modules.sessions.context import SessionContext
from server.modules.learning.context import LearningContext, TeachingMaterials, default_progress
from server.modules.learning.emotional_support import ReplyRoute, SupportTurn, strip_attachment_block
from server.application.gateway.contracts import TeachingConfigurationError
from server.application.gateway.dispatch import TurnTask

logger = logging.getLogger(__name__)


# 恢复学习状态、选择主题及模式、准备情绪历史和引导会话，并保存教学快照。
class StudyPreparation:
    # 初始化依赖与内部状态。
    def __init__(self, repository):
        self.repository = repository

    # 读取最近情绪支持记录。
    async def _emotion_history(self, context: SessionContext) -> tuple[SupportTurn, ...]:
        recent = await asyncio.to_thread(
            self.repository.recent_completed_turns,
            context.session_id,
            user_id=context.user_id,
            workspace_id=context.workspace_id,
            limit=3,
        )
        history: list[SupportTurn] = []
        for row in recent:
            if row.reply_route in (None, ReplyRoute.STUDY):
                if not history:
                    history.append(SupportTurn(user_text="", assistant_text="", route=ReplyRoute.STUDY))
                break
            if row.reply_route not in (ReplyRoute.SUPPORT, ReplyRoute.SAFETY_CHECK, ReplyRoute.URGENT):
                break
            history.append(SupportTurn(
                user_text=strip_attachment_block(row.input_text),
                assistant_text=row.final_text or "",
                route=ReplyRoute(row.reply_route),
            ))
        return tuple(reversed(history))

    # 生成教学状态及引导方案快照。
    @staticmethod
    def _learning_snapshot(task: TurnTask) -> dict[str, Any]:
        guided_session = task.teaching_materials.guided_session
        blueprint = guided_session.get("guided_blueprint") or {}
        return {
            "learning_context": task.learning_context,
            "learning_progress": task.learning_progress,
            "guided_session_id": task.guided_session_id,
            "guided_blueprint_id": str(blueprint.get("id") or "") or None,
            "guided_blueprint_snapshot_sha256": (
                hashlib.sha256(json.dumps(blueprint, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
                if blueprint else None
            ),
            "guided_session_attempts": int(guided_session.get("attempts") or 0),
            "guided_session_status": str(guided_session.get("status") or "active"),
        }

    # 准备教学任务并校验执行权后保存快照。
    async def _prepare_routed_study_turn(self, task: TurnTask) -> TurnTask:
        task = await self._prepare_study_task(task)
        from server.application.worker.fencing import current_turn_execution_context
        execution = current_turn_execution_context()
        written = await asyncio.to_thread(
            self.repository.set_turn_learning_state,
            task.turn_id,
            **self._learning_snapshot(task),
            **({"expected_claim_generation": execution.claim_generation} if execution else {}),
        )
        if not written:
            raise asyncio.CancelledError
        return task

    # 恢复学习状态并组装教学材料。
    async def _prepare_study_task(self, task: TurnTask) -> TurnTask:
        context = task.context
        user_text = task.user_text if task.user_text is not None else task.content
        if task.model_profile is not None:
            from server.runtime.models.factory import get_global_model_factory

            factory = get_global_model_factory()
            profile = factory.config.profile(task.model_profile)
            if not factory.profile_available(task.model_profile):
                raise ValueError(f"模型 {profile.label} 暂不可用，请联系管理员配置模型服务。")
        # 恢复历史教学信息，优先使用本轮学生的选择。
        previous_context, progress = await asyncio.to_thread(
            self.repository.latest_learning_state, context.session_id
        )
        await asyncio.to_thread(self.repository.expire_guided_sessions, session_id=context.session_id)
        # The current turn carries the learner's choice. Older clients can omit it.
        learning_context = task.learning_context or previous_context or LearningContext()
        topic_changed = (
            task.learning_context is not None
            and previous_context is not None
            and task.learning_context.topic_id != previous_context.topic_id
        )
        mode_changed = (
            task.learning_context is not None
            and previous_context is not None
            and task.learning_context.mode != previous_context.mode
        )
        # 更换主题后重置旧主题的进度。
        if topic_changed:
            progress = None
        if previous_context is not None and previous_context.mode == "socratic" and (topic_changed or mode_changed):
            await asyncio.to_thread(self.repository.end_guided_sessions, session_id=context.session_id)
        if learning_context is not None and progress is None:
            progress = default_progress(learning_context)
        learning_topic = None
        if learning_context is not None and learning_context.topic_id:
            learning_topic = await asyncio.to_thread(
                self.repository.teaching_topic,
                context.workspace_id,
                learning_context.topic_id,
            )
            if learning_topic is None:
                catalog = await asyncio.to_thread(
                    self.repository.get_teaching_catalog,
                    context.workspace_id,
                )
                if catalog["catalog"].get("topics"):
                    raise TeachingConfigurationError(
                        f"学习主题不可用：“{learning_context.topic_name or learning_context.topic_id}”，请重新选择主题。"
                    )
        # 仅引导模式创建或恢复专属引导会话。
        guided_session: dict[str, Any] = {}
        if learning_context is not None and learning_context.mode == "socratic":
            guided_blueprint = await asyncio.to_thread(
                self.repository.select_guided_blueprint,
                workspace_id=context.workspace_id,
                topic_id=learning_context.topic_id or "",
            ) if learning_context.topic_id else None
            guided_session = await asyncio.to_thread(
                self.repository.start_or_resume_guided_session,
                session_id=context.session_id,
                workspace_id=context.workspace_id,
                user_id=context.user_id,
                topic_id=learning_context.topic_id or "",
                first_message=user_text,
                guided_blueprint=guided_blueprint,
            )
        # 知识掌握查询异常时使用空数据。
        mastery = {}
        read_mastery = getattr(self.repository, "concept_mastery", None)
        if read_mastery is not None:
            try:
                mastery = await asyncio.to_thread(read_mastery, user_id=context.user_id, workspace_id=context.workspace_id)
            except Exception:
                logger.warning("Student concept mastery temporarily unavailable")
        teaching_materials = TeachingMaterials(
            learning_topic=learning_topic or {},
            guided_session=guided_session,
            guided_blueprint=guided_session.get("guided_blueprint", {}),
            concept_mastery=mastery,
        )
        return replace(
            task,
            learning_context=learning_context,
            learning_progress=progress,
            teaching_materials=teaching_materials,
            guided_session_id=guided_session.get("id"),
        )

