from agents.state import AgentState
from generation.llm import build_chat_model, generate_structured
from schema.schema import RouteDecision

# Picking one of two routes needs little thinking.
router_llm = build_chat_model(effort="low", max_tokens=2000)

ROUTER_PROMPT = """
You are the routing component of SEC Sentinel.

Classify the user's question into exactly one category.

ANSWER:
The user wants information from a single filing.

COMPARISON:
The user wants to compare a current filing with a previous filing,
or asks what changed, was added, removed, or modified.
"""


def router_node(
        state:AgentState
):
    # Supplying an exact comparison date is an explicit comparison request.
    if state.get("comparison_filing_date"):
        return {"route": "COMPARISON"}

    decision = generate_structured(
        router_llm, RouteDecision, ROUTER_PROMPT, state["query"]
    )

    return {"route": decision.route}

def answer_node(
        state:AgentState,
        answer_service
):
    result = answer_service.answer(
        ticker=state["ticker"],
        form_type=state["form_type"],
        filing_date=state["filing_date"],
        section=state["section"],
        query=state["query"]
    )

    return {
        "answer": result.text,
        "citations": result.citations,
        "sources": result.sources
    }

def comparison_node(
    state: AgentState,
    comparison_service
):

    result = comparison_service.compare(
        ticker=state["ticker"],
        form_type=state["form_type"],
        filing_date=state["filing_date"],
        comparison_filing_date=state["comparison_filing_date"],
        section=state["section"],
        query=state["query"]
    )

    return {
        "answer": result.text,
        "citations": result.citations,
        "sources": result.previous_sources + result.current_sources
    }


def citation_check_node(
    state: AgentState,
    citation_checker
):
    answer, citations, verification = citation_checker.check(
        query=state["query"],
        answer=state["answer"],
        citations=state["citations"],
        sources=state["sources"],
        section=state["section"] if state["route"] == "COMPARISON" else None
    )

    return {
        "answer": answer,
        "citations": citations,
        "verification": verification
    }
