from datetime import date
from types import SimpleNamespace

import pytest

from agents import supervisor
from agents.graph import build_graph
from exceptions.custom_exceptions import NotFoundException, ServiceException
from schema.schema import Citation, Correction, Task, TaskPlan, Verification

REQUEST = {
    "ticker": "AAPL", "form_type": "10-K", "filing_date": "2026-11-03",
    "comparison_filing_date": None, "section": None, "query": "Both?",
}


def plan_of(monkeypatch, *agents):
    plan = TaskPlan(tasks=[
        Task(agent=agent, question=f"Part {number}?")
        for number, agent in enumerate(agents, start=1)
    ])
    monkeypatch.setattr(supervisor, "generate_structured", lambda *_: plan)


@pytest.mark.parametrize("state, model_agent, expected", [
    ({"section": "Risk Factors", "comparison_filing_date": "x"}, None, "RISK_DIFF"),
    ({"section": "Business", "comparison_filing_date": "x"}, None, "COMPARISON"),
    ({"section": "Cybersecurity"}, "RISK_DIFF", "COMPARISON"),
    ({"section": None, "comparison_filing_date": "x"}, "ANSWER", "COMPARISON"),
    ({"section": None}, "RISK_DIFF", "RISK_DIFF"),
    ({"section": None}, "ANSWER", "ANSWER"),
    ({"section": "Financial Statements", "comparison_filing_date": "x"}, "QUANT", "QUANT"),
    ({"section": "Financial Statements", "comparison_filing_date": "x"}, "ANSWER", "COMPARISON"),
    ({"section": "Management Discussion and Analysis", "comparison_filing_date": "x"}, "RISK_DIFF", "COMPARISON"),
    ({"section": None, "comparison_filing_date": "x"}, "QUANT", "QUANT"),
])
def test_picks_the_agent(monkeypatch, state, model_agent, expected):
    def fake(*_):
        assert model_agent, "the model should not be asked"
        return TaskPlan(tasks=[Task(agent=model_agent, question="Reworded")])

    monkeypatch.setattr(supervisor, "generate_structured", fake)
    [task] = supervisor.supervisor_node({"query": "Q", **state})["tasks"]
    assert (task.agent, task.question) == (expected, "Q")


@pytest.mark.parametrize("agents, comparison_date, expected", [
    ((), None, ["ANSWER"]),
    ((), "x", ["COMPARISON"]),
    (("ANSWER", "QUANT"), None, ["ANSWER", "QUANT"]),
    # The date is used by the other task, so the lookup stays a lookup.
    (("ANSWER", "COMPARISON"), "x", ["ANSWER", "COMPARISON"]),
    (("ANSWER", "ANSWER"), "x", ["COMPARISON", "COMPARISON"]),
    # Too many parts: one agent gets the whole question instead.
    (("ANSWER", "QUANT", "COMPARISON", "RISK_DIFF"), None, ["ANSWER"]),
])
def test_plans(monkeypatch, agents, comparison_date, expected):
    plan_of(monkeypatch, *agents)
    tasks = supervisor.supervisor_node(
        {"query": "Q", "comparison_filing_date": comparison_date}
    )["tasks"]
    assert [task.agent for task in tasks] == expected


def passage(number, text):
    return Citation(
        number=number, ticker="AAPL", form_type="10-K",
        filing_date=date(2026, 11, 3), accession_number="1", section="S",
        chunk_index=0, text=text,
    )


def run(answer, quant, check=None):
    """Runs a two-part question through the real graph with fake services."""
    def service(method, outcome, wrap=lambda result: result):
        def call(**_):
            if isinstance(outcome, Exception):
                raise outcome
            text, citations = outcome
            return wrap(SimpleNamespace(
                text=text, citations=citations, sources=citations
            ))
        return SimpleNamespace(**{method: call})

    return build_graph(
        answer_service=service("answer", answer),
        comparison_service=None,
        quant_service=service("calculate", quant, lambda r: (r, True)),
        citation_checker=SimpleNamespace(check=check) if check else None,
    ).invoke(REQUEST)


def test_joins_the_parts_and_numbers_shared_passages_once(monkeypatch):
    plan_of(monkeypatch, "ANSWER", "QUANT")
    state = run(
        ("In Cupertino [1], see [2].", [passage(1, "a"), passage(2, "b")]),
        ("Margin 5% [1][2].", [passage(1, "b"), passage(2, "c")]),
    )
    assert state["answer"] == (
        "### Part 1?\n\nIn Cupertino [1], see [2].\n\n"
        "### Part 2?\n\nMargin 5% [2][3]."
    )
    assert [(c.number, c.text) for c in state["citations"]] == [
        (1, "a"), (2, "b"), (3, "c")
    ]
    # Code did the arithmetic in only one of the parts.
    assert state["calculated"] is False


def test_each_part_is_checked_with_its_own_question(monkeypatch):
    plan_of(monkeypatch, "ANSWER", "QUANT")
    seen = []

    def check(**kwargs):
        seen.append((kwargs["query"], kwargs["answer"], kwargs["coverage"]))
        fixes = [Correction(original="x", replacement="y", reason="z")]
        return kwargs["answer"] + "!", kwargs["citations"], (
            Verification(status="corrected", corrections=fixes)
            if len(seen) == 1 else Verification(status="passed")
        )

    state = run(("one", []), ("two", []), check)
    assert [(query, answer) for query, answer, _ in seen] == [
        ("Part 1?", "one"), ("Part 2?", "two")
    ]
    assert seen[0][2] is None and "arithmetic" in seen[1][2]
    assert "one!" in state["answer"] and "two!" in state["answer"]
    assert state["verification"].status == "corrected"
    assert len(state["verification"].corrections) == 1


def test_one_failed_part_does_not_lose_the_other(monkeypatch):
    plan_of(monkeypatch, "ANSWER", "QUANT")
    state = run(NotFoundException("No filing."), ("two", []))
    assert "This part could not be answered: No filing." in state["answer"]
    assert "two" in state["answer"]


def test_fails_when_every_part_fails(monkeypatch):
    plan_of(monkeypatch, "ANSWER", "QUANT")
    with pytest.raises(ServiceException):
        run(ServiceException("down"), ServiceException("down"))


def test_a_single_failed_question_is_an_error(monkeypatch):
    plan_of(monkeypatch, "ANSWER")
    with pytest.raises(NotFoundException):
        run(NotFoundException("No filing."), None)
