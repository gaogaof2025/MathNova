"""Turn-level LangGraph routing. The teaching graph owns its durable checkpoint."""

from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from server.application.gateway.dispatch import TurnTask
from server.modules.learning.emotional_support import ReplyRoute, RouteDecision
from server.infrastructure.observability.tracing import trace_span


class TurnGraphState(TypedDict, total=False):
    task: TurnTask
    decision: RouteDecision
    text: str


def _route(state):
    decision = state.get("decision")
    if decision is None or decision.route == ReplyRoute.STUDY:
        return "teaching"
    if decision.route in (ReplyRoute.SAFETY_CHECK, ReplyRoute.URGENT):
        return "safety_response"
    return "casual_chat" if decision.support_kind == "casual_chat" else "emotional_support"


def build_turn_graph(executor):
    """Use transient state for each turn; durable writes stay in the turn executor."""
    async def classify(state):
        task = state["task"]
        if not task.emotion_routing:
            return {}
        task, decision = await executor._route_emotional_turn(task)
        return {"task": task, "decision": decision}

    async def teaching(state):
        task = state["task"]
        with trace_span("graph.teaching"):
            text = await executor._run_engine(task)
            return {"text": await executor._finalize_learning(task, text)}

    def support_node(name):
        async def respond(state):
            with trace_span(f"graph.{name}"):
                text, decision = await executor._respond_to_emotional_turn(
                    state["task"], state["decision"]
                )
                return {"text": text, "decision": decision}
        return respond

    graph = StateGraph(TurnGraphState)
    graph.add_node("intent_router", classify)
    graph.add_node("teaching", teaching)
    routes = ("casual_chat", "emotional_support", "safety_response")
    for name in routes:
        graph.add_node(name, support_node(name))
    graph.add_edge(START, "intent_router")
    graph.add_conditional_edges("intent_router", _route, {
        name: name for name in (*routes, "teaching")
    })
    for name in (*routes, "teaching"):
        graph.add_edge(name, END)
    return graph.compile(checkpointer=False)
