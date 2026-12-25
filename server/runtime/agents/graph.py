"""Durable teaching graph with Coordinator, tools and joined Worker result subgraph."""
from langgraph.graph import StateGraph, START, END

from server.runtime.agents.state import AgentState
from server.runtime.agents.coordinator.node import coordinator_node, get_coordinator_toolset
from server.infrastructure.database.mysql.config import DatabaseConfig
from server.infrastructure.database.mysql.engine import create_engine
from server.infrastructure.database.mysql.langgraph_checkpointer import MySQLCheckpointSaver
from server.infrastructure.config.settings import settings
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
        return "worker"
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


async def build_agent(collect_worker_results=None):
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

    async def worker(state: AgentState, config: RunnableConfig):
        if collect_worker_results is None:
            return {"runtime_wait_for_workers": True}
        configurable = config.get("configurable", {})
        message = await collect_worker_results(
            configurable["thread_id"], configurable["turn_id"]
        )
        return {
            "messages": [message] if message is not None else [],
            "runtime_wait_for_workers": message is None,
        }

    worker_graph = StateGraph(AgentState)
    worker_graph.add_node("collect_results", _trace_node("worker", worker))
    worker_graph.add_edge(START, "collect_results")
    worker_graph.add_edge("collect_results", END)
    workflow.add_node("worker", worker_graph.compile(checkpointer=False))
    workflow.add_conditional_edges(
        "worker",
        lambda state: END if state.get("runtime_wait_for_workers") else "coordinator",
        {"coordinator": "coordinator", END: END},
    )
    workflow.add_edge(START, "coordinator")
    workflow.add_conditional_edges(
        "coordinator",
        _route_after_coordinator,
        {"coordinator": "coordinator", "tools": "tools", END: END}
    )
    workflow.add_conditional_edges(
        "tools",
        _route_after_tools,
        {"coordinator": "coordinator", "worker": "worker"},
    )

    # LangGraph state is durable MySQL state; schema ownership stays with Alembic.
    checkpointer = MySQLCheckpointSaver(create_engine(DatabaseConfig.from_runtime(settings.database_runtime)))

    compiled = workflow.compile(checkpointer=checkpointer)
    return compiled, checkpointer
