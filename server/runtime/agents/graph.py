"""
Agent 状态图构建模块。

该模块负责编译 LangGraph 状态图，将 Coordinator 节点与工具执行节点
编排为可持久化的推理流水线，是整个 Agentic 系统的拓扑骨架。
主要功能包括：
- 提供 `build_agent()` 工厂函数，构建并返回已编译的 StateGraph 实例。
- 定义图的结构：Coordinator（决策节点）↔ ToolNode（工具执行节点），
  通过 `tools_condition` 条件边实现有工具调用时循环、无工具调用时终止。
- 挂载 MySQL 持久化检查点，使跨 Worker 通知的多次推理
  能共享同一 session 的历史上下文。

Functions:
    build_agent()
        构建、配置并编译 Agentic 状态图。主要步骤：
        - 以 `AgentState` 为状态类型创建 `StateGraph`。
        - 注册 `coordinator` 节点（Coordinator 推理逻辑）。
        - 注册 `tools` 节点（ToolNode，内置 spawn_worker、send_message、task_stop_tool）。
        - 添加边：START → coordinator；coordinator 经 tools_condition 分叉到 tools 或 END；
          tools 执行完毕后无条件回到 coordinator。
        - 创建 SQLite 检查点并挂载到 compile 中，用于跨推理轮次的状态持久化。

Dependencies:
    - `server.runtime.agents.state.AgentState`: 图的状态类型定义。
    - `server.runtime.agents.coordinator.node.coordinator_node`: Coordinator 节点的异步推理函数。
    - `server.runtime.tools.control.worker`: 提供 spawn_worker 与 send_message 工具。
    - `server.runtime.tools.control.task_stop`: 提供 TaskStop 强制终止工具。

Side effects:
    - 首次调用时连接已由 Alembic 初始化的 MySQL checkpoint 表。
    - 返回的编译图实例可直接用于 `ainvoke` / `astream` 等 LangGraph 运行时 API。
"""
from langgraph.graph import StateGraph, START, END

from server.runtime.agents.state import AgentState
from server.runtime.tools.control.task_stop import task_stop_tool
from server.runtime.agents.coordinator.node import coordinator_node, get_coordinator_toolset
from server.infrastructure.database.mysql.config import DatabaseConfig
from server.infrastructure.database.mysql.engine import create_engine
from server.infrastructure.database.mysql.langgraph_checkpointer import MySQLCheckpointSaver
from server.infrastructure.config.settings import settings
from server.runtime.tools.control.worker import spawn_worker, send_message
from server.runtime.tools.execution.node import RuntimeToolNode
from server.runtime.tools.registry.catalog import physical_tool_manager
from server.infrastructure.observability.tracing import trace_span
from langchain_core.runnables import RunnableConfig


def _route_after_coordinator(state: AgentState):
    if state.get("runtime_continue"):
        return "coordinator"
    messages = state.get("messages", [])
    if messages and getattr(messages[-1], "tool_calls", None):
        return "tools"
    return END


def _route_after_tools(state: AgentState):
    """Joined Workers form a runtime barrier, not a prompt-level suggestion."""
    if state.get("runtime_wait_for_workers"):
        return END
    return "coordinator"


def _trace_node(name, node):
    async def execute(state: AgentState, config: RunnableConfig) -> dict:
        with trace_span(f"graph.{name}", node=name) as trace:
            debug_question = trace.question_from(state.get("messages")) if trace else False
            result = await node(state, config)
            if trace:
                messages = result.get("messages", ())
                trace.metadata["output_messages"] = len(messages)
                trace.metadata["wait_for_workers"] = bool(result.get("runtime_wait_for_workers"))
                if name == "coordinator":
                    for message in reversed(messages):
                        if getattr(message, "type", None) == "ai":
                            if debug_question:
                                trace.output_text("response", message)
                            trace.metadata["tool_calls"] = len(getattr(message, "tool_calls", ()))
                            break
            return result

    return execute


async def build_agent():
    """
    构建并编译 Agentic 状态图。
    Returns:
        编译后的 StateGraph 实例，包含 Coordinator 和 MySQL 检查点。

    """
    workflow = StateGraph(AgentState)
    await physical_tool_manager.start_extensions()
    tool_node = RuntimeToolNode(get_coordinator_toolset)
    workflow.add_node("coordinator", _trace_node("coordinator", coordinator_node))
    workflow.add_node("tools", _trace_node("tools", tool_node))

    workflow.add_edge(START, "coordinator")
    workflow.add_conditional_edges(
        "coordinator",
        _route_after_coordinator,
        {"coordinator": "coordinator", "tools": "tools", END: END}
    )
    workflow.add_conditional_edges(
        "tools",
        _route_after_tools,
        {"coordinator": "coordinator", END: END},
    )

    # LangGraph state is durable MySQL state; schema ownership stays with Alembic.
    checkpointer = MySQLCheckpointSaver(create_engine(DatabaseConfig.from_runtime(settings.database_runtime)))

    compiled = workflow.compile(checkpointer=checkpointer)
    return compiled, checkpointer
