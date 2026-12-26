"""One node per agent. agents/supervisor.py runs them task by task."""
from agents.state import AgentState
from prompts.quant_prompt import QUANT_COVERAGE
from prompts.risk_diff_prompt import RISK_DIFF_COVERAGE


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


def quant_node(
    state: AgentState,
    quant_service
):
    result, calculated = quant_service.calculate(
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
        "sources": result.sources,
        "calculated": calculated
    }


def citation_check_node(
    state: AgentState,
    citation_checker
):
    coverage = None
    if state["route"] == "RISK_DIFF":
        coverage = RISK_DIFF_COVERAGE
    elif state.get("calculated"):
        coverage = QUANT_COVERAGE

    answer, citations, verification = citation_checker.check(
        query=state["query"],
        answer=state["answer"],
        citations=state["citations"],
        sources=state["sources"],
        section=state["section"] if state["route"] == "COMPARISON" else None,
        coverage=coverage
    )

    return {
        "answer": answer,
        "citations": citations,
        "verification": verification,
        # A corrected line was rewritten by the model, not by the calculator.
        "calculated": (
            state.get("calculated", False) and not verification.corrections
        )
    }
