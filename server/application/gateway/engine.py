# 文件职责：连接 LangGraph 执行、教学与个性化上下文、实时事件和会话记录。
"""Single-owner LangGraph engine hosted by the Backend Gateway process."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from typing import Any, Protocol

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage

from server.runtime.agents.coordinator.runtime import CoordinatorRuntime
from server.modules.sessions.context import SessionContext
from server.modules.learning.context import LearningContext, LearningProgress, TeachingMaterials
from server.infrastructure.observability.context import bind_telemetry_context, current_telemetry_context
from server.runtime.agents.workers.task_manager import global_task_manager
from server.runtime.models.selection import (
    bind_model_profile,
    bind_thinking_enabled,
    current_model_profile,
    current_thinking_enabled,
)
from server.runtime.agents.workers.events import global_worker_event_bus
from server.runtime.context.compression.internal_context import (
    looks_like_internal_output,
    public_transcript_messages,
    sanitize_public_output,
)
from server.application.gateway.contracts import GatewayEventType


EngineEventSink = Callable[
    [str, str, GatewayEventType, dict], Awaitable[None]
]
_CHECKPOINT_READ_TIMEOUT_S = 0.5
_TRANSCRIPT_PERSIST_TIMEOUT_S = 1.0
_BACKGROUND_CANCEL_DRAIN_TIMEOUT_S = 0.25
logger = logging.getLogger(__name__)


# 连接 LangGraph 执行、教学与个性化上下文、实时事件和会话记录。
class AgentEngine(Protocol):
    # 启动运行所需组件。
    async def start(self, event_sink: EngineEventSink) -> None: ...
    # 执行智能体轮次并返回回答。
    async def run_turn(self, context: SessionContext, turn_id: str, content: str, *, learning_context: LearningContext | None = None, learning_progress: LearningProgress | None = None, teaching_materials: TeachingMaterials | None = None, model_profile: str | None = None, thinking_enabled: bool = True) -> str: ...
    async def inject(self, context: SessionContext, content: str) -> str | None: ...
    # 取消轮次。
    async def cancel_turn(self, context: SessionContext, turn_id: str) -> None: ...
    # 删除会话。
    async def delete_session(self, context: SessionContext) -> None: ...
    # 关闭组件并释放资源。
    async def close(self) -> None: ...


# 连接 LangGraph 执行、教学与个性化上下文、实时事件和会话记录。
class LangGraphAgentEngine:
    """Own exactly one graph/checkpointer/runtime instance for the process."""

    # 初始化依赖与内部状态。
    def __init__(self) -> None:
        self._app = None
        self._connection = None
        self._runtime: CoordinatorRuntime | None = None
        self._event_sink: EngineEventSink | None = None
        self._started = False
        self._session_model_profiles: dict[str, str | None] = {}
        self._foreground_outputs: dict[str, list[str]] = {}
        self._abandoned_tasks: set[asyncio.Task[Any]] = set()
        self._background_tasks: set[asyncio.Task[Any]] = set()
        self._session_thinking_enabled: dict[str, bool] = {}

    # 启动运行所需组件。
    async def start(self, event_sink: EngineEventSink) -> None:
        if self._started:
            return
        from server.runtime.agents.graph import build_agent
        from server.runtime.agents.coordinator.node import init_snip_tool

        self._event_sink = event_sink
        self._runtime = CoordinatorRuntime(global_worker_event_bus, self._invoke)
        try:
            self._app, self._connection = await build_agent(self._runtime.collect_worker_results)
            init_snip_tool(self._app)
        except BaseException:
            await self._runtime.close()
            self._runtime = None
            raise
        self._started = True

    # 构造并传递事件。
    async def _emit(
        self,
        turn_id: str,
        session_id: str,
        event_type: GatewayEventType,
        payload: dict | None = None,
    ) -> None:
        if event_type == GatewayEventType.MESSAGE_DELTA:
            payload = {"delta": "", "background": bool((payload or {}).get("background"))}
        if self._event_sink is not None:
            await self._event_sink(turn_id, session_id, event_type, payload or {})

    # 运行 LangGraph 并转换流式事件。
    async def _invoke(
        self,
        messages,
        context: SessionContext,
        background: bool,
        turn_id: str,
        learning_context: LearningContext | None = None,
        learning_progress: LearningProgress | None = None,
        teaching_materials: TeachingMaterials | None = None,
    ) -> None:
        if self._app is None:
            raise RuntimeError("Agent engine is not started")
        selected_profile = current_model_profile() or self._session_model_profiles.get(
            context.storage_key
        )
        selected_thinking = current_thinking_enabled()
        if selected_thinking is None:
            selected_thinking = self._session_thinking_enabled.get(
                context.storage_key, True
            )
        if (
            current_model_profile() != selected_profile
            or current_thinking_enabled() != selected_thinking
        ):
            with bind_model_profile(selected_profile), bind_thinking_enabled(selected_thinking):
                await self._invoke(
                    messages,
                    context,
                    background,
                    turn_id,
                    learning_context,
                    learning_progress,
                    teaching_materials,
                )
            return
        # 将用户、会话、模型和教学参数绑定给 LangGraph。
        configurable = {
            "thread_id": context.session_id,
            "auth_session_id": context.auth_session_id,
            "turn_id": turn_id,
            "user_id": context.user_id,
            "workspace_id": context.workspace_id,
            "channel": context.channel,
            "model_profile": selected_profile,
            "learning_context": learning_context.model_dump(mode="json") if learning_context else None,
            "learning_progress": learning_progress.model_dump(mode="json") if learning_progress else None,
            **(teaching_materials or TeachingMaterials()).model_dump(mode="json"),
        }
        telemetry = current_telemetry_context()
        if telemetry is None and self._runtime is not None:
            telemetry = self._runtime.telemetry_context(context.session_id)
        if telemetry is not None:
            configurable.update(telemetry.configurable())
        config = {"recursion_limit": 64, "configurable": configurable}
        if background:
            await self._emit(
                turn_id,
                context.session_id,
                GatewayEventType.WORKER_UPDATE,
                {"phase": "coordinator_resume"},
            )
        active_tool_node = False
        observed_tool_events = False
        active_tools: dict[str, str] = {}
        suppressed_model_runs: set[str] = set()
        anonymous_suppressed_model_stream = False
        guided_mode = learning_context is not None and learning_context.mode == "socratic"
        last_guided_activity = 0.0
        telemetry_binding = (
            bind_telemetry_context(telemetry)
            if telemetry is not None
            else nullcontext()
        )
        from server.modules.personalization import injection
        # 个性化信息属于辅助上下文，异常时继续正常教学。
        reference = None
        if not background and learning_context is not None:
            question = next((m.content for m in reversed(messages) if isinstance(m, HumanMessage) and m.id == turn_id), "")
            try:
                reference = await asyncio.wait_for(
                    injection.build(context, turn_id, question, learning_context.mode,
                                    getattr(teaching_materials, "conversation_history", None)),
                    timeout=5,
                )
            except Exception as exc:
                logger.warning("Teaching context skipped (%s)", type(exc).__name__)
        with telemetry_binding, injection.bind(reference):
            # 开始消费 LangGraph 异步事件流。
            event_stream = self._app.astream_events(
                {"messages": messages}, config=config, version="v2"
            )
            async for event in event_stream:
                metadata = event.get("metadata", {})
                node = metadata.get("langgraph_node")
                event_name = event.get("event")
                if event_name == "on_chat_model_start" and node == "coordinator":
                    anonymous_suppressed_model_stream = False
                    continue
                if event_name == "on_chat_model_end" and node == "coordinator":
                    anonymous_suppressed_model_stream = False
                    continue
                if event_name == "on_chat_model_stream" and node == "coordinator":
                    if background:
                        continue
                    chunk = event.get("data", {}).get("chunk")
                    if not isinstance(chunk, AIMessageChunk):
                        continue
                    run_id = str(event.get("run_id") or "")
                    if run_id in suppressed_model_runs or (
                        not run_id and anonymous_suppressed_model_stream
                    ):
                        continue
                    if _is_internal_model_event(metadata):
                        if run_id:
                            suppressed_model_runs.add(run_id)
                        else:
                            anonymous_suppressed_model_stream = True
                        continue
                    if guided_mode and not chunk.content:
                        # Keep the timeout monitor active during private reasoning.
                        # Public answer tokens below stream immediately in either mode.
                        now = asyncio.get_running_loop().time()
                        if now - last_guided_activity >= 5:
                            last_guided_activity = now
                            await self._emit(turn_id, context.session_id, GatewayEventType.MESSAGE_DELTA,
                                             {"delta": "", "background": background})
                        continue
                    if chunk.content:
                        if looks_like_internal_output(chunk.content):
                            if run_id:
                                suppressed_model_runs.add(run_id)
                            else:
                                anonymous_suppressed_model_stream = True
                            continue
                        if not background and isinstance(chunk.content, str):
                            self._foreground_outputs.setdefault(turn_id, []).append(
                                chunk.content
                            )
                        await self._emit(
                            turn_id,
                            context.session_id,
                            GatewayEventType.MESSAGE_DELTA,
                            {"delta": chunk.content, "background": background},
                        )
                    reasoning = chunk.additional_kwargs.get("reasoning_content")
                    if reasoning and not guided_mode and not looks_like_internal_output(reasoning):
                        await self._emit(
                            turn_id,
                            context.session_id,
                            GatewayEventType.MESSAGE_DELTA,
                            {"delta": reasoning, "channel": "reasoning", "background": background},
                        )
                elif event_name == "on_chain_end" and node == "coordinator" and guided_mode and not background:
                    output = event.get("data", {}).get("output")
                    if isinstance(output, dict):
                        for message in reversed(output.get("messages", [])):
                            if isinstance(message, AIMessage):
                                if not message.tool_calls and isinstance(message.content, str):
                                    self._foreground_outputs[turn_id] = [message.content]
                                break
                elif event_name == "on_chain_start" and node == "tools" and not active_tool_node:
                    active_tool_node = True
                    observed_tool_events = False
                elif event_name == "on_tool_start":
                    observed_tool_events = True
                    tool_id = str(event.get("run_id") or event.get("name") or uuid.uuid4())
                    tool_name = str(event.get("name") or "工具")
                    active_tools[tool_id] = tool_name
                    await self._emit(
                        turn_id,
                        context.session_id,
                        GatewayEventType.TOOL_STARTED,
                        {"name": tool_name},
                    )
                elif event_name == "on_tool_end":
                    observed_tool_events = True
                    tool_id = str(event.get("run_id") or event.get("name") or "")
                    tool_name = active_tools.pop(tool_id, str(event.get("name") or "工具"))
                    await self._emit(
                        turn_id,
                        context.session_id,
                        GatewayEventType.TOOL_COMPLETED,
                        {"name": tool_name},
                    )
                elif event_name == "on_tool_error":
                    observed_tool_events = True
                    tool_id = str(event.get("run_id") or event.get("name") or "")
                    tool_name = active_tools.pop(tool_id, str(event.get("name") or "工具"))
                    await self._emit(
                        turn_id,
                        context.session_id,
                        GatewayEventType.TOOL_FAILED,
                        {"name": tool_name},
                    )
                elif event_name == "on_chain_end" and node == "tools" and active_tool_node:
                    active_tool_node = False
                    if not observed_tool_events:
                        await self._emit(
                            turn_id,
                            context.session_id,
                            GatewayEventType.TOOL_COMPLETED,
                            {"name": "tool"},
                        )
                    try:
                        await self._apply_pending_snips(context)
                    except Exception as error:
                        logger.warning(
                            "Unable to apply pending transcript snips",
                            exc_info=True,
                        )

    # 执行智能体轮次并返回回答。
    async def run_turn(
        self,
        context: SessionContext,
        turn_id: str,
        content: str,
        *,
        learning_context: LearningContext | None = None,
        learning_progress: LearningProgress | None = None,
        teaching_materials: TeachingMaterials | None = None,
        model_profile: str | None = None,
        thinking_enabled: bool = True,
    ) -> str:
        self._session_model_profiles[context.storage_key] = model_profile
        self._session_thinking_enabled[context.storage_key] = thinking_enabled
        self._foreground_outputs[turn_id] = []
        try:
            with bind_model_profile(model_profile), bind_thinking_enabled(thinking_enabled):
                return await self._run_selected_turn(
                    context,
                    turn_id,
                    content,
                    learning_context=learning_context,
                    learning_progress=learning_progress,
                    teaching_materials=teaching_materials,
                )
        finally:
            self._foreground_outputs.pop(turn_id, None)

    # 按选定模型及教学设置执行轮次。
    async def _run_selected_turn(self, context: SessionContext, turn_id: str, content: str, *, learning_context: LearningContext | None = None, learning_progress: LearningProgress | None = None, teaching_materials: TeachingMaterials | None = None) -> str:
        if self._runtime is None or self._app is None:
            raise RuntimeError("Agent engine is not started")
        message = HumanMessage(content=content, id=turn_id)
        await self._runtime.submit_user_turn(
            context, message, learning_context, learning_progress,
            teaching_materials,
        )
        config = {"configurable": {
            "thread_id": context.session_id,
            "user_id": context.user_id,
            "workspace_id": context.workspace_id,
            "channel": context.channel,
        }}
        state_messages: list[Any] = []
        state_error: Exception | None = None
        try:
            state = await self._await_bounded(
                self._app.aget_state(config),
                timeout_s=_CHECKPOINT_READ_TIMEOUT_S,
                task_name=f"checkpoint-read:{context.session_id}",
            )
            state_messages = list(state.values.get("messages", []))
        except asyncio.CancelledError:
            raise
        except Exception as error:
            state_error = error
            logger.warning(
                "Unable to read final graph checkpoint; using streamed output "
                "session_id=%s turn_id=%s error=%s",
                context.session_id,
                turn_id,
                str(error),
            )
        from server.modules.sessions.transcripts import record_transcript
        from server.runtime.security.output_guard import check_output, check_output_rules, OutputBlocked

        # Validate the selected final answer before any public transcript write.
        selected = next((sanitize_public_output(item.content) for item in reversed(state_messages)
                         if isinstance(item, AIMessage) and item.content), None)
        if selected is None:
            selected = sanitize_public_output("".join(self._foreground_outputs.get(turn_id, [])))
        await check_output(selected)
        verified_messages = []
        for item in public_transcript_messages(state_messages):
            if not isinstance(item, (HumanMessage, AIMessage)):
                continue
            if isinstance(item, AIMessage):
                if item.tool_calls:
                    continue
                try:
                    check_output_rules(str(item.content or ""))
                except OutputBlocked:
                    continue
                item = item.model_copy(update={"additional_kwargs": {}})
            verified_messages.append(item)

        if state_messages:
            self._schedule_transcript_persistence(
                record_transcript,
                context.session_id,
                verified_messages,
                user_id=context.user_id,
                workspace_id=context.workspace_id,
            )
        for item in reversed(state_messages):
            if isinstance(item, AIMessage) and item.content:
                return sanitize_public_output(item.content)
        streamed_output = sanitize_public_output(
            "".join(self._foreground_outputs.get(turn_id, []))
        )
        if streamed_output:
            return streamed_output
        if state_error is not None:
            raise state_error
        return ""

    async def inject(self, context: SessionContext, content: str) -> str | None:
        if self._runtime is None:
            raise RuntimeError("Agent engine is not started")
        return await self._runtime.inject_user_message(
            context,
            HumanMessage(content=content, id=str(uuid.uuid4())),
        )

    # 取消轮次。
    async def cancel_turn(self, context: SessionContext, turn_id: str) -> None:
        global_task_manager.cancel_turn(context.session_id, turn_id, reason="gateway_cancelled")

    # 删除会话。
    async def delete_session(self, context: SessionContext) -> None:
        self._session_model_profiles.pop(context.storage_key, None)
        self._session_thinking_enabled.pop(context.storage_key, None)
        if self._runtime is not None:
            await self._runtime.release_session(context.session_id)
        if self._app is not None:
            checkpointer = getattr(self._app, "checkpointer", None)
            if checkpointer is not None and hasattr(checkpointer, "adelete_thread"):
                await checkpointer.adelete_thread(
                    context.session_id,
                    workspace_id=context.workspace_id,
                    user_id=context.user_id,
                )

    # 应用待处理的上下文精简请求。
    async def _apply_pending_snips(self, context: SessionContext) -> None:
        if self._app is None:
            return
        from server.runtime.context.compression.snip_compact import snip_by_id_range

        config = {"configurable": {
            "thread_id": context.session_id,
            "user_id": context.user_id,
            "workspace_id": context.workspace_id,
            "channel": context.channel,
        }}
        state = await self._await_bounded(
            self._app.aget_state(config),
            timeout_s=_CHECKPOINT_READ_TIMEOUT_S,
            task_name=f"snip-checkpoint-read:{context.session_id}",
        )
        messages = state.values.get("messages", [])
        for message in reversed(messages):
            if not getattr(message, "tool_calls", None):
                continue
            if message.additional_kwargs.get("_snip_applied"):
                continue
            for tool_call in message.tool_calls:
                if tool_call.get("name") != "SnipTool":
                    continue
                args = tool_call.get("args", {})
                if args.get("to_id"):
                    result = snip_by_id_range(
                        messages, to_id=args["to_id"], from_id=args.get("from_id")
                    )
                    if result.tokens_freed:
                        await self._await_bounded(
                            self._app.aupdate_state(
                                config, {"messages": result.messages}
                            ),
                            timeout_s=_CHECKPOINT_READ_TIMEOUT_S,
                            task_name=f"snip-checkpoint-write:{context.session_id}",
                        )
                message.additional_kwargs["_snip_applied"] = True
                return

    # 在限定时间内等待任务。
    async def _await_bounded(
        self,
        awaitable: Awaitable[Any],
        *,
        timeout_s: float,
        task_name: str,
    ) -> Any:
        task = asyncio.ensure_future(awaitable)
        task.set_name(task_name)
        try:
            done, _pending = await asyncio.wait({task}, timeout=timeout_s)
        except asyncio.CancelledError:
            await self._cancel_background_task(task)
            raise
        if not done:
            await self._cancel_background_task(task)
            raise asyncio.TimeoutError(f"{task_name} exceeded {timeout_s:g}s")
        return task.result()

    # 取消后台任务。
    async def _cancel_background_task(self, task: asyncio.Task[Any]) -> None:
        if task.done():
            self._consume_background_task(task)
            return
        task.cancel()
        try:
            done, pending = await asyncio.wait(
                {task}, timeout=_BACKGROUND_CANCEL_DRAIN_TIMEOUT_S
            )
        except asyncio.CancelledError:
            self._detach_background_task(task)
            raise
        for completed in done:
            self._consume_background_task(completed)
        for abandoned in pending:
            self._detach_background_task(abandoned)

    # 解除后台任务跟踪。
    def _detach_background_task(self, task: asyncio.Task[Any]) -> None:
        self._abandoned_tasks.add(task)
        task.add_done_callback(self._consume_background_task)

    # 回收后台任务结果。
    def _consume_background_task(self, task: asyncio.Task[Any]) -> None:
        self._abandoned_tasks.discard(task)
        self._background_tasks.discard(task)
        if task.cancelled():
            return
        try:
            task.exception()
        except asyncio.CancelledError:
            return

    # 调度聊天记录持久化。
    def _schedule_transcript_persistence(
        self,
        record_transcript: Callable[..., Awaitable[Any]],
        session_id: str,
        messages: list[Any],
        *,
        user_id: str | None,
        workspace_id: str | None,
    ) -> None:
        task = asyncio.create_task(
            self._persist_transcript_best_effort(
                record_transcript,
                session_id,
                messages,
                user_id=user_id,
                workspace_id=workspace_id,
            ),
            name=f"transcript-persist:{session_id}",
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._consume_background_task)

    # 尽力保存聊天记录并隔离保存异常。
    async def _persist_transcript_best_effort(
        self,
        record_transcript: Callable[..., Awaitable[Any]],
        session_id: str,
        messages: list[Any],
        *,
        user_id: str | None,
        workspace_id: str | None,
    ) -> None:
        try:
            await self._await_bounded(
                record_transcript(
                    session_id,
                    messages,
                    user_id=user_id,
                    workspace_id=workspace_id,
                ),
                timeout_s=_TRANSCRIPT_PERSIST_TIMEOUT_S,
                task_name=f"transcript-write:{session_id}",
            )
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.warning(
                "Transcript persistence did not complete session_id=%s error=%s",
                session_id,
                str(error),
            )

    # 关闭组件并释放资源。
    async def close(self) -> None:
        if not self._started:
            return
        background_tasks = list(self._background_tasks)
        for task in background_tasks:
            task.cancel()
        if background_tasks:
            await asyncio.gather(*background_tasks, return_exceptions=True)
        if self._runtime is not None:
            await self._runtime.close()
        from server.runtime.tools.registry.catalog import physical_tool_manager
        from server.modules.sessions.transcripts import global_session_storage

        await global_session_storage.close()
        await physical_tool_manager.close()
        if self._connection is not None:
            if hasattr(self._connection, "aclose"):
                await self._connection.aclose()
            elif hasattr(self._connection, "close"):
                await self._connection.close()
        self._runtime = None
        self._app = None
        self._connection = None
        self._started = False


# 区分内部辅助模型调用与公开事件。
def _is_internal_model_event(metadata: dict) -> bool:
    """Keep compaction/model-maintenance streams out of the public chat."""
    return bool(
        metadata.get("compression_internal") is True
        or metadata.get("guided_revision") is True
        or metadata.get("model_role") in {"compression", "utility_compact"}
        or metadata.get("usage_purpose") == "compact"
    )
