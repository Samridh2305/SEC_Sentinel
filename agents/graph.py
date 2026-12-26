from functools import partial

from langgraph.constants import START, END
from langgraph.graph import StateGraph

from agents.nodes import (
    answer_node,
    comparison_node,
    risk_diff_node,
    quant_node,
    citation_check_node
)
from agents.state import AgentState
from agents.supervisor import (
    check_task,
    collect_node,
    combine_node,
    next_step,
    run_task,
    supervisor_node
)


def build_graph(
        answer_service,
        comparison_service,
        citation_checker=None,
        risk_diff_service=None,
        quant_service=None
):
    """supervisor -> (agent -> citation check -> collect) per task -> combine

    Tasks run one after another: the agents share one database session,
    which must not be used from several threads.
    """
    graph = StateGraph(AgentState)

    graph.add_node("supervisor", supervisor_node)
    graph.add_node("collect", collect_node)
    graph.add_node("combine", combine_node)

    agents = {
        "ANSWER": partial(answer_node, answer_service=answer_service),
        "COMPARISON": partial(
            comparison_node, comparison_service=comparison_service
        ),
    }
    # Without its own service, a task goes to the closest general agent.
    agents["RISK_DIFF"] = (
        partial(risk_diff_node, risk_diff_service=risk_diff_service)
        if risk_diff_service else agents["COMPARISON"]
    )
    agents["QUANT"] = (
        partial(quant_node, quant_service=quant_service)
        if quant_service else agents["ANSWER"]
    )

    # Every kind of answer is checked before the user sees it.
    after_agent = "collect"
    if citation_checker:
        after_agent = "citation_check"
        graph.add_node(
            "citation_check",
            partial(check_task, partial(
                citation_check_node, citation_checker=citation_checker
            ))
        )
        graph.add_edge("citation_check", "collect")

    for name, node in agents.items():
        graph.add_node(name.lower(), partial(run_task, node))
        graph.add_edge(name.lower(), after_agent)

    steps = {name: name.lower() for name in agents} | {"combine": "combine"}
    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges("supervisor", next_step, steps)
    graph.add_conditional_edges("collect", next_step, steps)
    graph.add_edge("combine", END)

    return graph.compile()
