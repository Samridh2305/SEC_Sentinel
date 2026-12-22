from langgraph.constants import START, END
from langgraph.graph import StateGraph

from agents.nodes import (
    router_node,
    answer_node,
    comparison_node,
    citation_check_node
)
from agents.state import AgentState


def build_graph(
        answer_service,
        comparison_service,
        citation_checker=None
):
    graph=StateGraph(AgentState)

    graph.add_node(
        "router",
        router_node
    )

    graph.add_node(
        "answer",
        lambda state: answer_node(state, answer_service)
    )

    graph.add_node(
        "comparison",
        lambda state:comparison_node(state, comparison_service)
    )

    graph.add_edge(START,"router")

    graph.add_conditional_edges(
        "router",

        lambda state: state["route"],

        {
            "ANSWER": "answer",
            "COMPARISON": "comparison"
        }
    )

    # Both kinds of answer are checked before the user sees them.
    last_step = END

    if citation_checker:
        graph.add_node(
            "citation_check",
            lambda state: citation_check_node(state, citation_checker)
        )
        graph.add_edge("citation_check", END)
        last_step = "citation_check"

    graph.add_edge(
        start_key="answer",
        end_key=last_step
    )

    graph.add_edge(
        start_key="comparison",
        end_key=last_step
    )

    return graph.compile()