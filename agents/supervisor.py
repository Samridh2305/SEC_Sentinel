"""Plans which agents answer a question, and joins their answers."""
from agents.state import AgentState
from common.logger import logger
from exceptions.custom_exceptions import AppException
from generation.citations import merge_answers, strip_citations
from generation.llm import build_chat_model, generate_structured
from prompts.supervisor_prompt import MAX_TASKS, SUPERVISOR_PROMPT
from schema.schema import Task, TaskPlan, Verification
from services.risk_diff_service import RISK_FACTORS

# Choosing agents needs little thinking.
supervisor_llm = build_chat_model(effort="low", max_tokens=4000)

# Sections with figures, where a comparison may need arithmetic instead.
FIGURE_SECTIONS = ("Financial Statements", "Management Discussion and Analysis")


def settled_agent(
    section: str | None, comparison_filing_date: str | None
) -> str | None:
    """The agent when the user's selections decide it without a model."""
    if not (section and comparison_filing_date):
        return None
    if section == RISK_FACTORS:
        return "RISK_DIFF"
    return None if section in FIGURE_SECTIONS else "COMPARISON"


def supervisor_node(state: AgentState) -> dict:
    query = state["query"]
    section = state.get("section")
    comparison_date = state.get("comparison_filing_date")

    settled = settled_agent(section, comparison_date)
    if settled:
        return {"tasks": [Task(agent=settled, question=query)], "results": []}

    tasks = generate_structured(
        supervisor_llm, TaskPlan, SUPERVISOR_PROMPT, query
    ).tasks

    # Risk diffs compare only the Risk Factors section.
    if section not in (None, RISK_FACTORS):
        tasks = [
            Task(agent="COMPARISON", question=task.question)
            if task.agent == "RISK_DIFF" else task
            for task in tasks
        ]
    # Supplying a comparison date is an explicit comparison request.
    if comparison_date and all(task.agent == "ANSWER" for task in tasks):
        tasks = [
            Task(agent="COMPARISON", question=task.question) for task in tasks
        ]

    unique = []
    for task in tasks:
        if task not in unique:
            unique.append(task)

    if len(unique) > MAX_TASKS:
        # Dropping parts silently would look like a complete answer.
        logger.warning("Supervisor planned %s tasks", len(unique))
        unique = []
    if len(unique) <= 1:
        # The user's own words, not the model's version of them.
        agent = unique[0].agent if unique else (
            "COMPARISON" if comparison_date else "ANSWER"
        )
        unique = [Task(agent=agent, question=query)]

    return {"tasks": unique, "results": []}


def next_step(state: AgentState) -> str:
    """The agent of the first task without a result, or "combine"."""
    done = len(state["results"])
    if done < len(state["tasks"]):
        return state["tasks"][done].agent
    return "combine"


def run_task(node, state: AgentState) -> dict:
    """Run one agent on the current task and store its draft."""
    task = state["tasks"][len(state["results"])]
    draft = {
        "agent": task.agent,
        "question": task.question,
        "citations": [],
        "sources": [],
        "verification": None,
        "risk_diff": None,
        "calculated": False,
        "error": None,
    }
    try:
        draft |= node({**state, "query": task.question})
    except AppException as exc:
        # One failed part must not lose the others.
        if len(state["tasks"]) == 1:
            raise
        logger.warning("%s task failed: %s", task.agent, exc.detail)
        draft["error"] = exc
    return {"draft": draft}


def check_task(node, state: AgentState) -> dict:
    """Check the draft against that agent's own sources and question."""
    draft = state["draft"]
    if draft["error"]:
        return {}
    checked = node({
        **state,
        "query": draft["question"],
        "route": draft["agent"],
        "answer": draft["answer"],
        "citations": draft["citations"],
        "sources": draft["sources"],
        "calculated": draft["calculated"],
    })
    return {"draft": {**draft, **checked}}


def collect_node(state: AgentState) -> dict:
    return {"results": state["results"] + [state["draft"]]}


def combine_node(state: AgentState) -> dict:
    """Joins the checked answers in code, so nothing unchecked is added."""
    results = state["results"]
    succeeded = [result for result in results if not result["error"]]
    if not succeeded:
        raise results[0]["error"]

    if len(results) == 1:
        text, citations = results[0]["answer"], results[0]["citations"]
        verification = results[0]["verification"]
    else:
        text, citations = merge_answers([
            (
                f"### {strip_citations(result['question'])}\n\n"
                + (
                    f"This part could not be answered: {result['error'].detail}"
                    if result["error"] else result["answer"]
                ),
                result["citations"],
            )
            for result in results
        ])
        verification = _merge_verifications(
            [result["verification"] for result in succeeded]
        )

    return {
        "answer": text,
        "citations": citations,
        "verification": verification,
        "risk_diff": next(
            (r["risk_diff"] for r in succeeded if r["risk_diff"]), None
        ),
        # Only when it holds for every part of the answer.
        "calculated": all(result["calculated"] for result in succeeded),
    }


def _merge_verifications(
    verifications: list[Verification | None],
) -> Verification | None:
    checks = [check for check in verifications if check]
    if not checks:
        return None
    statuses = {check.status for check in checks}
    # The most cautious status speaks for the whole answer.
    status = next(
        s for s in ("unchecked", "corrected", "passed") if s in statuses
    )
    return Verification(
        status=status,
        corrections=[c for check in checks for c in check.corrections],
    )
