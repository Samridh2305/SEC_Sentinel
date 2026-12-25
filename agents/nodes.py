from agents.state import AgentState
from generation.llm import build_chat_model, generate_structured
from prompts.risk_diff_prompt import RISK_DIFF_COVERAGE
from schema.schema import RouteDecision
from services.risk_diff_service import RISK_FACTORS

# Picking a route needs little thinking.
router_llm = build_chat_model(effort="low", max_tokens=2000)

ROUTER_PROMPT = """
You are the routing component of SEC Sentinel.

Classify the user's question into exactly one category.

ANSWER:
The user wants information from a single filing.

COMPARISON:
The user wants to compare a current filing with a previous filing,
or asks what changed, was added, removed, or modified.

RISK_DIFF:
A COMPARISON about the company's risk factors: which risks were added,
removed, expanded or changed in the Risk Factors section. Not for other
topics, even if the question uses the word "risk", such as how
cybersecurity risk is managed or how market risk exposure changed.
"""


def router_node(
        state:AgentState
):
    section = state.get("section")
    comparing = bool(state.get("comparison_filing_date"))

    # A chosen section and comparison date settle the route without a model.
    if comparing and section:
        return {
            "route": "RISK_DIFF" if section == RISK_FACTORS else "COMPARISON"
        }

    route = generate_structured(
        router_llm, RouteDecision, ROUTER_PROMPT, state["query"]
    ).route

    # Risk diffs compare only the Risk Factors section.
    if route == "RISK_DIFF" and section not in (None, RISK_FACTORS):
        route = "COMPARISON"
    # Supplying a comparison date is an explicit comparison request.
    if route == "ANSWER" and comparing:
        route = "COMPARISON"

    return {"route": route}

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


def risk_diff_node(
    state: AgentState,
    risk_diff_service
):
    result, stats = risk_diff_service.compare(
        ticker=state["ticker"],
        form_type=state["form_type"],
        filing_date=state["filing_date"],
        comparison_filing_date=state["comparison_filing_date"],
        query=state["query"]
    )

    return {
        "answer": result.text,
        "citations": result.citations,
        "sources": result.sources,
        "risk_diff": stats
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
        section=state["section"] if state["route"] == "COMPARISON" else None,
        coverage=(
            RISK_DIFF_COVERAGE if state["route"] == "RISK_DIFF" else None
        )
    )

    return {
        "answer": answer,
        "citations": citations,
        "verification": verification
    }
