"""In-process execution implementation behind the turn-dispatch port."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

from gateway.contracts import GatewayEventType, TurnStatus
from core.agent_runtime import configured_budget
from core.langsmith_tracing import TraceRun, current_turn_trace, trace_span, trace_turn
from core.vision_execution import attached_image_names, bind_image_turn, image_turn_timeout
from core.rbac import Permission
from gateway.dispatch import TurnTask
from gateway.engine import AgentEngine
from gateway.state import TurnExecutionState
from core.model_runtime.usage import UsageAttributionContext, bind_usage_attribution
from server.agent import emotional_support
from server.quota.contracts import FinishTurn


EventSink = Callable[[str, str, GatewayEventType, dict], Awaitable[None]]
logger = logging.getLogger(__name__)
_EXERCISE_RESULT_RE = re.compile(r"<!--\s*exercise-result:\s*(\{.*?\})\s*-->", re.DOTALL)
_GUIDED_RESULT_RE = re.compile(r"<!--\s*guided-result:\s*(\{.*?\})\s*-->", re.DOTALL)
_CANCEL_DRAIN_TIMEOUT_S = 0.25
_DEFAULT_FIRST_TOKEN_TIMEOUT_S = 180.0
_DEFAULT_STREAM_IDLE_TIMEOUT_S = 90.0


def _coordinator_stream_timeouts() -> tuple[float, float]:
    """Return the first-token and stream-idle limits for the coordinator route."""

    try:
        from configs.settings import settings

        config = settings._config
        route = config.get("model_routes", {}).get("coordinator", {})
        preset_names = [route.get("primary"), *(route.get("fallbacks", []) or [])]
        policies = [
            config.get("model_presets", {}).get(name, {}).get("timeouts", {})
            for name in preset_names
            if name
        ]
        policies = [policy for policy in policies if policy]
        if policies:
            return (
                max(float(policy.get("first_token_s", _DEFAULT_FIRST_TOKEN_TIMEOUT_S)) for policy in policies),
                max(float(policy.get("stream_idle_s", _DEFAULT_STREAM_IDLE_TIMEOUT_S)) for policy in policies),
            )
    except (AttributeError, KeyError, TypeError, ValueError):
        pass
    return _DEFAULT_FIRST_TOKEN_TIMEOUT_S, _DEFAULT_STREAM_IDLE_TIMEOUT_S


class TurnExecutionTimeoutError(TimeoutError):
    """Raised when a turn workflow does not settle within its deadline."""

    def __init__(
        self,
        timeout_s: float,
        *,
        reason: str = "absolute",
        idle_s: float | None = None,
    ) -> None:
        if reason == "first_token":
            message = f"turn execution produced no activity within {idle_s or timeout_s:g}s"
        elif reason == "idle":
            message = f"turn execution was idle for {idle_s or timeout_s:g}s"
        else:
            message = f"turn execution exceeded {timeout_s:g}s"
        super().__init__(message)
        self.timeout_s = timeout_s
        self.reason = reason
        self.idle_s = idle_s


def _extract_result(pattern: re.Pattern[str], text: str) -> tuple[str, dict[str, Any] | None]:
    match = pattern.search(text)
    if match is None:
        return text.strip(), None
    try:
        value = json.loads(match.group(1))
    except json.JSONDecodeError:
        return pattern.sub("", text).strip(), None
    return pattern.sub("", text).strip(), value if isinstance(value, dict) else None


class InProcessTurnExecutor:
    """Runs and finalizes turn work for the memory dispatcher."""

    def __init__(
        self,
        engine: AgentEngine,
        repository: TurnExecutionState,
        emit: EventSink,
        on_turn_completed: Callable[[str], None] | None = None,
        *,
        turn_timeout_s: float | None = None,
        first_token_timeout_s: float | None = None,
        stream_idle_timeout_s: float | None = None,
        prepare_study_turn: Callable[[TurnTask], Awaitable[TurnTask]] | None = None,
        conversation_summaries: Any | None = None,
    ) -> None:
        self._engine = engine
        self._repository = repository
        self._emit = emit
        self._on_turn_completed = on_turn_completed
        self._prepare_study_turn = prepare_study_turn
        self._conversation_summaries = conversation_summaries
        self._abandoned_tasks: set[asyncio.Task[Any]] = set()
        self._activity_events: dict[str, asyncio.Event] = {}
        self._activity_waits_for_first_token: dict[str, bool] = {}
        self._explicit_turn_timeout = turn_timeout_s is not None
        self._turn_timeout_s = float(
            turn_timeout_s
            if turn_timeout_s is not None
            else configured_budget("coordinator").max_duration_s
        )
        default_first_token_s, default_stream_idle_s = _coordinator_stream_timeouts()
        self._first_token_timeout_s = float(
            first_token_timeout_s
            if first_token_timeout_s is not None
            else default_first_token_s
        )
        self._stream_idle_timeout_s = float(
            stream_idle_timeout_s
            if stream_idle_timeout_s is not None
            else default_stream_idle_s
        )
        if self._turn_timeout_s <= 0:
            raise ValueError("turn_timeout_s must be greater than zero")
        if self._first_token_timeout_s <= 0:
            raise ValueError("first_token_timeout_s must be greater than zero")
        if self._stream_idle_timeout_s <= 0:
            raise ValueError("stream_idle_timeout_s must be greater than zero")
        parameters = inspect.signature(engine.run_turn).parameters
        parameter_count = len(parameters)
        self._accepts_learning = parameter_count >= 6
        self._accepts_teaching_materials = parameter_count >= 7
        self._accepts_model_profile = "model_profile" in parameters
        self._accepts_thinking_enabled = "thinking_enabled" in parameters

    def mark_activity(
        self,
        turn_id: str,
        event_type: GatewayEventType | None = None,
    ) -> None:
        """Wake the timeout monitor when the engine emits turn activity."""

        if event_type in {
            GatewayEventType.TOOL_COMPLETED,
            GatewayEventType.TOOL_FAILED,
            GatewayEventType.TURN_HANDOVER,
            GatewayEventType.WORKER_UPDATE,
        }:
            self._activity_waits_for_first_token[turn_id] = True
        elif event_type is None or event_type in {
            GatewayEventType.MESSAGE_DELTA,
            GatewayEventType.TOOL_STARTED,
        }:
            self._activity_waits_for_first_token[turn_id] = False
        event = self._activity_events.get(turn_id)
        if event is not None:
            event.set()
    async def run(self, task: TurnTask, execution_context: Any | None = None) -> None:
        mode = task.learning_context.mode if task.learning_context else "explain"
        with trace_turn(
            task.context.session_id, task.turn_id, task.content, mode=mode,
            metadata_only=task.emotion_routing or self._conversation_summaries is not None,
        ) as trace:
            if trace is not None:
                trace.metadata.update(task.context.observability_attributes)
            await self._execute_turn(task, execution_context, trace)

    async def _execute_turn(
        self, task: TurnTask, execution_context: Any | None, trace: TraceRun | None,
    ) -> None:
        fence = self._fence(execution_context)
        await asyncio.to_thread(
            self._repository.update_turn,
            task.turn_id,
            TurnStatus.RUNNING,
            **fence,
        )
        await self._emit(task.turn_id, task.context.session_id, GatewayEventType.TURN_STARTED, {"status": TurnStatus.RUNNING.value})
        quota_heartbeat_task: asyncio.Task[None] | None = None
        try:
            service = getattr(self._repository, "quota_service", None)
            if service is not None and task.reservation_id is not None:
                started = await asyncio.to_thread(
                    service.begin_reservation,
                    task.reservation_id,
                )
                if not started:
                    raise RuntimeError("quota reservation is no longer active")
                quota_heartbeat_task = asyncio.create_task(
                    self._quota_heartbeat(task.reservation_id, service),
                    name=f"quota-lease:{task.turn_id}",
                )
            # A fenced Worker passes its freshly-resolved authorization context.
            # Re-check immediately before the model/tool execution boundary.
            if execution_context is not None and hasattr(execution_context, "require"):
                execution_context.require(Permission.AGENT_TURN_SUBMIT)
            attribution = UsageAttributionContext(
                request_id=task.turn_id,
                user_id=task.context.user_id,
                workspace_id=task.context.workspace_id,
                conversation_id=task.context.session_id,
                turn_id=task.turn_id,
                reservation_id=task.reservation_id,
                # The fenced execution context identifies the queue consumer,
                # not an agent Worker. Actual sub-agent calls rebind usage at
                # the Worker tool boundary with their semantic worker ID.
                worker_id=None,
                purpose="coordinator",
            )
            with bind_usage_attribution(attribution):
                final_text, updated = await self._run_turn_with_timeout(
                    task, execution_context
                )
                updated_status = getattr(updated, "status", TurnStatus.COMPLETED)
                if updated_status != TurnStatus.COMPLETED:
                    if trace:
                        trace.set_status(updated_status.value)
                    await self._emit_terminal_for_state(
                        task, updated, execution_context=execution_context
                    )
                    await self._finish_quota(task)
                    return
        except asyncio.CancelledError:
            await self._engine.cancel_turn(task.context, task.turn_id)
            updated = await asyncio.to_thread(
                self._repository.update_turn,
                task.turn_id,
                TurnStatus.CANCELLED,
                **fence,
            )
            if getattr(updated, "status", TurnStatus.CANCELLED) == TurnStatus.CANCELLED:
                await asyncio.to_thread(
                    self._repository.ensure_event,
                    turn_id=task.turn_id,
                    session_id=task.context.session_id,
                    event_type=GatewayEventType.TURN_CANCELLED,
                    payload={"status": TurnStatus.CANCELLED.value},
                    **fence,
                )
            await self._finish_quota(task)
            raise
        except Exception as error:
            if trace:
                status = "timeout" if isinstance(error, TimeoutError) else (
                    "denied" if isinstance(error, PermissionError) else "failed"
                )
                trace.set_status(status, type(error).__name__)
            await self._converge_failed_turn(task, error, execution_context)
            return
        finally:
            if quota_heartbeat_task is not None:
                quota_heartbeat_task.cancel()
                await asyncio.gather(quota_heartbeat_task, return_exceptions=True)
        await self._finish_quota(task)
        completion = self._completion_payload(task, updated, final_text)
        await self._emit(task.turn_id, task.context.session_id, GatewayEventType.MESSAGE_COMPLETED, completion)
        await self._emit(task.turn_id, task.context.session_id, GatewayEventType.TURN_COMPLETED, {"status": TurnStatus.COMPLETED.value, **completion})
        if trace:
            trace.output_text("answer", final_text)
        if self._on_turn_completed is not None and completion.get("learning_report_eligible", True):
            self._on_turn_completed(task.context.session_id)
        if self._conversation_summaries is not None:
            self._conversation_summaries.schedule(task.context)

    @staticmethod
    def _completion_payload(task: TurnTask, updated: Any, final_text: str) -> dict[str, Any]:
        payload: dict[str, Any] = {"content": final_text}
        if task.emotion_routing:
            payload["learning_report_eligible"] = updated.learning_report_eligible
        learning_context = getattr(updated, "learning_context", None) or task.learning_context
        if (learning_context is not None and learning_context.mode == "socratic"
                and getattr(updated, "learning_report_eligible", True)):
            payload["replace_streamed_content"] = True
        return payload

    async def _converge_failed_turn(
        self, task: TurnTask, error: BaseException, execution_context: Any | None = None
    ) -> None:
        updated = await asyncio.to_thread(
            self._repository.update_turn,
            task.turn_id,
            TurnStatus.FAILED,
            error_kind=type(error).__name__,
            error_message="这次回复暂未完成，请稍后再试。" if task.emotion_routing else str(error),
            **self._fence(execution_context),
        )
        await self._emit_terminal_for_state(
            task,
            updated,
            fallback_error=error,
            execution_context=execution_context,
        )
        await self._finish_quota(task)

    async def _emit_terminal_for_state(
        self,
        task: TurnTask,
        updated: Any,
        *,
        fallback_error: BaseException | None = None,
        execution_context: Any | None = None,
    ) -> None:
        updated_status = getattr(updated, "status", TurnStatus.FAILED)
        if updated_status == TurnStatus.FAILED:
            error_kind = getattr(updated, "error_kind", None) or (
                type(fallback_error).__name__
                if fallback_error is not None
                else "turn_failed"
            )
            error_message = getattr(updated, "error_message", None) or str(
                fallback_error or "turn execution failed"
            )
            await self._emit(
                task.turn_id,
                task.context.session_id,
                GatewayEventType.TURN_FAILED,
                {
                    "status": TurnStatus.FAILED.value,
                    "error_kind": error_kind,
                    "message": error_message[:500],
                },
            )
        elif updated_status == TurnStatus.CANCELLED:
            await asyncio.to_thread(
                self._repository.ensure_event,
                turn_id=task.turn_id,
                session_id=task.context.session_id,
                event_type=GatewayEventType.TURN_CANCELLED,
                payload={"status": TurnStatus.CANCELLED.value},
                **self._fence(execution_context),
            )
        elif updated_status == TurnStatus.COMPLETED:
            final_text = getattr(updated, "final_text", "") or ""
            completion = self._completion_payload(task, updated, final_text)
            await self._emit(
                task.turn_id,
                task.context.session_id,
                GatewayEventType.MESSAGE_COMPLETED,
                completion,
            )
            await self._emit(
                task.turn_id,
                task.context.session_id,
                GatewayEventType.TURN_COMPLETED,
                {"status": TurnStatus.COMPLETED.value, **completion},
            )

    async def _run_turn_workflow(
        self, task: TurnTask, execution_context: Any | None = None
    ) -> tuple[str, Any]:
        route_fields = {}
        if self._conversation_summaries is not None and task.safety_hint is None:
            task = replace(task, conversation_history=await self._conversation_summaries.window(task.context))
        if task.emotion_routing:
            task, decision = await self._route_emotional_turn(task)
            if decision.route == emotional_support.ReplyRoute.STUDY:
                final_text = await self._run_engine(task)
                final_text, exercise_state = await self._finalize_learning(task, final_text)
            else:
                final_text, decision = await self._respond_to_emotional_turn(task, decision)
                exercise_state = None
            route_fields["reply_route"] = decision.route.value
        else:
            final_text = await self._run_engine(task)
            final_text, exercise_state = await self._finalize_learning(task, final_text)
        updated = await asyncio.to_thread(
            self._repository.update_turn,
            task.turn_id,
            TurnStatus.COMPLETED,
            final_text=final_text,
            exercise_state=exercise_state,
            **route_fields,
            **self._fence(execution_context),
        )
        record = getattr(self._repository, "record_concept_mastery", None)
        if (record is not None and getattr(updated, "status", TurnStatus.COMPLETED) == TurnStatus.COMPLETED
                and route_fields.get("reply_route", "study") == "study"):
            try:
                from server.knowledge_graph.assessment import assess_answer
                assessments = await assess_answer(task)
                if assessments:
                    await asyncio.to_thread(record, turn_id=task.turn_id, user_id=task.context.user_id,
                                            workspace_id=task.context.workspace_id, assessments=assessments)
            except Exception as error:
                logger.warning("Concept assessment unavailable (%s)", type(error).__name__)
        return final_text, updated

    async def _route_emotional_turn(self, task: TurnTask) -> tuple[TurnTask, emotional_support.RouteDecision]:
        user_text = task.user_text or ""
        with trace_span("graph.intent_route") as span:
            if task.safety_hint is not None:
                decision = task.safety_hint
            elif task.conversation_history is not None:
                decision = await emotional_support.classify_turn(
                    user_text, task.emotion_history, conversation_history=task.conversation_history,
                    image_count=len(attached_image_names(task.content)) if task.content != user_text else 0,
                    learning_mode=task.learning_context.mode if task.learning_context else None,
                )
            else:
                decision = await emotional_support.classify_turn(user_text, task.emotion_history)
            learning = decision.route == emotional_support.ReplyRoute.STUDY
            if span is not None:
                span.metadata["route"] = "study" if learning else "emotion_support"
                if task.conversation_history is not None:
                    span.metadata.update({"recent_turns": len(task.conversation_history.recent_history),
                                          "summary_chars": len(task.conversation_history.summary),
                                          "pending_turns": len(task.conversation_history.pending_history),
                                          "image_count": len(attached_image_names(task.content))})
        trace = current_turn_trace()
        if trace is not None:
            trace.metadata["route"] = "study" if learning else "emotion_support"
        if learning:
            if self._prepare_study_turn is None:
                raise RuntimeError("Study preparation is unavailable")
            task = await self._prepare_study_turn(task)
            task = replace(task, teaching_materials=task.teaching_materials.model_copy(
                update={"acknowledge_emotion": decision.acknowledge_emotion}
            ))
            if trace is not None and (task.conversation_history is None or not task.conversation_history.contains_sensitive_history):
                trace.allow_learning_preview(task.context.session_id, task.content)
        return task, decision

    @staticmethod
    async def _respond_to_emotional_turn(
        task: TurnTask, decision: emotional_support.RouteDecision,
    ) -> tuple[str, emotional_support.RouteDecision]:
        text = task.user_text or ""
        if decision.route in (emotional_support.ReplyRoute.SAFETY_CHECK, emotional_support.ReplyRoute.URGENT):
            with trace_span("graph.emotion_support"):
                return emotional_support.safety_reply(decision, text, task.emotion_history), decision
        if decision.clarify:
            with trace_span("graph.emotion_support"):
                return emotional_support.CLARIFY_REPLY, decision
        if task.conversation_history is not None:
            result = await emotional_support.run_support(text, task.emotion_history, conversation_history=task.conversation_history)
        else:
            result = await emotional_support.run_support(text, task.emotion_history)
        return result.reply, result.decision

    async def _run_turn_with_timeout(
        self, task: TurnTask, execution_context: Any | None = None
    ) -> tuple[str, Any]:
        image_count = len(attached_image_names(task.content))
        timeout_s = self._turn_timeout_s if self._explicit_turn_timeout else image_turn_timeout(
            self._turn_timeout_s, image_count
        )
        try:
            with bind_image_turn(image_count, timeout_s):
                execution = asyncio.create_task(
                    self._run_turn_workflow(task, execution_context),
                    name=f"turn-workflow:{task.turn_id}",
                )
            activity_event = asyncio.Event()
            self._activity_events[task.turn_id] = activity_event
            self._activity_waits_for_first_token[task.turn_id] = True
            try:
                return await self._wait_for_execution(
                    task,
                    execution,
                    activity_event,
                    timeout_s,
                )
            except asyncio.CancelledError:
                # The outer executor owns the external-cancellation signal and
                # will call cancel_turn exactly once after this cleanup returns.
                await self._cancel_and_drain(
                    task, execution, request_engine_cancel=False
                )
                raise
            except TurnExecutionTimeoutError:
                await self._cancel_and_drain(task, execution)
                raise
        finally:
            self._activity_events.pop(task.turn_id, None)
            self._activity_waits_for_first_token.pop(task.turn_id, None)

    async def _wait_for_execution(
        self,
        task: TurnTask,
        execution: asyncio.Task[tuple[str, Any]],
        activity_event: asyncio.Event,
        timeout_s: float,
    ) -> tuple[str, Any]:
        """Wait with first-token, stream-idle, and absolute turn deadlines."""

        loop = asyncio.get_running_loop()
        started = loop.time()
        observed_activity = not self._activity_waits_for_first_token.get(
            task.turn_id, True
        )
        activity_waiter = asyncio.create_task(
            activity_event.wait(),
            name=f"turn-activity:{task.turn_id}",
        )
        try:
            while True:
                elapsed = loop.time() - started
                remaining = timeout_s - elapsed
                if remaining <= 0:
                    raise TurnExecutionTimeoutError(timeout_s)
                idle_limit = (
                    self._stream_idle_timeout_s
                    if observed_activity
                    else self._first_token_timeout_s
                )
                done, _pending = await asyncio.wait(
                    {execution, activity_waiter},
                    timeout=min(remaining, idle_limit),
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if execution in done:
                    return execution.result()
                if activity_waiter in done:
                    observed_activity = not self._activity_waits_for_first_token.get(
                        task.turn_id, False
                    )
                    activity_event.clear()
                    activity_waiter = asyncio.create_task(
                        activity_event.wait(),
                        name=f"turn-activity:{task.turn_id}",
                    )
                    continue
                if loop.time() - started >= timeout_s:
                    raise TurnExecutionTimeoutError(timeout_s)
                raise TurnExecutionTimeoutError(
                    timeout_s,
                    reason="idle" if observed_activity else "first_token",
                    idle_s=idle_limit,
                )
        finally:
            if not activity_waiter.done():
                activity_waiter.cancel()
            await asyncio.gather(activity_waiter, return_exceptions=True)

    @staticmethod
    def _fence(execution_context: Any | None) -> dict[str, int]:
        generation = getattr(execution_context, "claim_generation", None)
        return (
            {"expected_claim_generation": int(generation)}
            if generation is not None
            else {}
        )

    async def _cancel_and_drain(
        self,
        task: TurnTask,
        execution: asyncio.Task[Any],
        *,
        request_engine_cancel: bool = True,
    ) -> None:
        if not execution.done():
            execution.cancel()
        pending_tasks: set[asyncio.Task[Any]] = {execution}
        if request_engine_cancel:
            pending_tasks.add(
                asyncio.create_task(
                    self._engine.cancel_turn(task.context, task.turn_id),
                    name=f"turn-cancel:{task.turn_id}",
                )
            )
        done, pending = await asyncio.wait(
            pending_tasks, timeout=_CANCEL_DRAIN_TIMEOUT_S
        )
        for pending_task in pending:
            pending_task.cancel()
            self._detach_task(pending_task)
        for completed_task in done:
            self._consume_task(completed_task)

    def _detach_task(self, task: asyncio.Task[Any]) -> None:
        self._abandoned_tasks.add(task)
        task.add_done_callback(self._consume_task)

    def _consume_task(self, task: asyncio.Task[Any]) -> None:
        self._abandoned_tasks.discard(task)
        if task.cancelled():
            return
        try:
            task.exception()
        except asyncio.CancelledError:
            return

    async def _finish_quota(self, task: TurnTask) -> None:
        service = getattr(self._repository, "quota_service", None)
        if service is None or task.reservation_id is None:
            return
        await asyncio.to_thread(
            service.finish_turn,
            FinishTurn(
                reservation_id=task.reservation_id,
                turn_id=task.turn_id,
                idempotency_key=f"turn-finished:{task.turn_id}",
            ),
        )

    async def _quota_heartbeat(self, reservation_id: str, service: Any) -> None:
        interval = max(1.0, float(getattr(service, "lease_seconds", 300)) / 3)
        while True:
            await asyncio.sleep(interval)
            active = await asyncio.to_thread(service.heartbeat, reservation_id)
            if not active:
                return

    async def _run_engine(self, task: TurnTask) -> str:
        kwargs: dict[str, Any] = {}
        if self._accepts_learning:
            kwargs.update(
                learning_context=task.learning_context,
                learning_progress=task.learning_progress,
                exercise_state=task.exercise_state,
            )
        if self._accepts_teaching_materials:
            kwargs["teaching_materials"] = task.teaching_materials.model_copy(update={"conversation_history": task.conversation_history})
        if self._accepts_model_profile:
            kwargs["model_profile"] = task.model_profile
        if self._accepts_thinking_enabled:
            kwargs["thinking_enabled"] = task.thinking_enabled
        return await self._engine.run_turn(
            task.context, task.turn_id, task.content, **kwargs
        )

    async def _finalize_learning(self, task: TurnTask, final_text: str) -> tuple[str, object]:
        if task.guided_session_id is not None:
            final_text, guided_result = _extract_result(_GUIDED_RESULT_RE, final_text)
            await asyncio.to_thread(self._repository.advance_guided_session, task.guided_session_id, tutor_message=final_text, known_concepts=(guided_result or {}).get("known_concepts"), misconceptions=(guided_result or {}).get("misconceptions"), completed=(guided_result or {}).get("status") == "completed")
            await asyncio.to_thread(self._repository.update_turn_guided_status, task.turn_id, status="completed" if (guided_result or {}).get("status") == "completed" else "active")
        exercise_state = task.exercise_state
        if task.exercise_session_id is not None and exercise_state is not None:
            final_text, result = _extract_result(_EXERCISE_RESULT_RE, final_text)
            try:
                if exercise_state.status == "idle":
                    question = str((result or {}).get("question") or final_text).strip()
                    await asyncio.to_thread(self._repository.record_exercise_question, task.exercise_session_id, question)
                    exercise_state = await asyncio.to_thread(self._repository.exercise_state, task.exercise_session_id)
                elif exercise_state.status == "awaiting_answer" and result and result.get("kind") == "grading":
                    matches = result.get("matches")
                    if not isinstance(matches, list):
                        raise ValueError("grading result must contain rubric matches")
                    exercise_state = await asyncio.to_thread(self._repository.grade_exercise_answer, task.exercise_session_id, answer=task.content, matches=matches, feedback=str(result.get("feedback") or ""))
            except ValueError:
                pass
        return final_text, exercise_state
