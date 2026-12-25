"""Each asynchronous specialized Worker executes as an observable subgraph."""

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from server.infrastructure.observability.tracing import trace_span


class WorkerState(TypedDict, total=False):
    profile: str
    result: Any


async def run_worker_graph(profile, execute):
    """Run the existing bounded Worker loop in its profile-specific graph node."""
    async def dispatch(state):
        return {}

    def execution_node(name):
        async def run(state):
            with trace_span(f"graph.worker.{name}", node=name):
                return {"result": await execute()}
        return run

    profiles = ("web_researcher", "web_reader", "visual_researcher", "custom_worker")
    workflow = StateGraph(WorkerState)
    workflow.add_node("dispatch", dispatch)
    workflow.add_edge(START, "dispatch")
    for name in profiles:
        workflow.add_node(name, execution_node(name))
        workflow.add_edge(name, END)
    workflow.add_conditional_edges(
        "dispatch",
        lambda state: state["profile"] if state["profile"] in profiles else "custom_worker",
        {name: name for name in profiles},
    )
    graph = workflow.compile(checkpointer=False)
    result = await graph.ainvoke({"profile": profile})
    return result["result"]
