"""LangGraph node backed by the exact ToolSet exposed to the Coordinator model."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from langchain_core.messages import ToolMessage
from langchain_core.runnables import RunnableConfig

from server.runtime.tools.execution.runtime import ToolSet
from server.runtime.agents.execution import configured_budget, global_agent_injections
from server.infrastructure.observability.tracing import current_trace, trace_span
from server.runtime.context.compression.tool_persistence import persist_tool_messages
from server.modules.retrieval.citations import EVIDENCE_TURN, TOOL_NAME
from server.modules.mind_maps.messages import MIND_MAP_TOOL


class RuntimeToolNode:
    def __init__(self, toolset_provider: Callable[[RunnableConfig], ToolSet]) -> None:
        self._toolset_provider = toolset_provider

    @staticmethod
    def _started_joined_worker(call: dict[str, Any], result: Any) -> bool:
        if call.get("name") != "spawn_worker" or not result.ok:
            return False
        payload = result.output
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except json.JSONDecodeError:
                return False
        if not isinstance(payload, dict) or payload.get("status") != "started":
            return False
        return bool(payload.get("join", call.get("args", {}).get("join", True)))

    async def __call__(self, state: dict[str, Any], config: RunnableConfig) -> dict[str, Any]:
        messages = state.get("messages", [])
        if not messages:
            return {"messages": []}
        tool_calls = list(getattr(messages[-1], "tool_calls", None) or [])
        toolset = self._toolset_provider(config)
        budget = configured_budget("coordinator")
        used_tool_calls = int(state.get("runtime_tool_calls", 0))
        over_budget = used_tool_calls + len(tool_calls) > budget.max_tool_calls
        if over_budget:
            from server.runtime.tools.execution.runtime import ToolExecutionError, ToolExecutionResult

            if current_trace():
                for call in tool_calls:
                    name = call.get("name", "")
                    run_name = f"tool.{name}" if toolset.has(name) else "tool.unavailable"
                    with trace_span(run_name, run_type="tool") as trace:
                        if trace:
                            trace.set_status("denied", "tool_budget_exhausted")
            results = [
                ToolExecutionResult(
                    tool_name=call.get("name", ""),
                    ok=False,
                    error=ToolExecutionError(
                        kind="tool_error",
                        message=(
                            "agent tool-call budget exhausted; no further tool execution is allowed"
                        ),
                    ),
                    attempts=0,
                )
                for call in tool_calls
            ]
        else:
            results = await toolset.execute_many(
                [(call.get("name", ""), call.get("args", {})) for call in tool_calls],
                config,
            )
        wait_for_workers = any(
            self._started_joined_worker(call, result)
            for call, result in zip(tool_calls, results, strict=True)
        )
        output = [
            ToolMessage(
                content=result.to_model_content(),
                tool_call_id=call.get("id", ""),
                name=call.get("name", ""),
                status="success" if result.ok else "error",
                artifact=result.model_dump(),
                additional_kwargs={
                    **({EVIDENCE_TURN: config.get("configurable", {}).get("turn_id")}
                       if call.get("name") == TOOL_NAME else {}),
                    **({"mind_map_turn_id": config.get("configurable", {}).get("turn_id")}
                       if call.get("name") == MIND_MAP_TOOL else {}),
                },
            )
            for call, result in zip(tool_calls, results)
        ]
        persistence_config = {
            **config,
            "configurable": {
                **config.get("configurable", {}),
                "max_tool_result_chars": budget.max_tool_result_chars,
            },
        }
        output = persist_tool_messages(output, persistence_config)
        session_id = str(config.get("configurable", {}).get("thread_id", ""))
        injections_used = int(state.get("runtime_injections", 0))
        follow_ups = await global_agent_injections.drain(
            session_id,
            limit=budget.injection_batch_size,
            remaining_total=max(0, budget.max_injections - injections_used),
        )
        if follow_ups:
            output.extend(follow_ups)
        return {
            "messages": output,
            "runtime_tool_calls": used_tool_calls + len(tool_calls),
            "runtime_injections": injections_used + len(follow_ups),
            "runtime_wait_for_workers": wait_for_workers,
            "runtime_stop_reason": "tool_budget" if over_budget else None,
        }
