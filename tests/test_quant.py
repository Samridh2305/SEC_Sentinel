from types import SimpleNamespace

import pytest

from agents import supervisor
from agents.graph import build_graph
from generation import quant_generator
from generation.quant_generator import (
    Calculation, CalculationPlan, Figure, QuantGenerator, run_plan,
)
from models.answer import Answer
from schema.schema import Correction, Task, TaskPlan, Verification
from services.quant_service import QuantService

TABLE = (
    "(In millions)\n| 2026 | 2025\nTotal net sales | 478,834 | 416,161\n"
    "Other income/(expense), net | 1,174 | (321)\n"
    "Net income | $132,175 | $112,010"
)


def make_chunk(text):
    return SimpleNamespace(
        ticker="AAPL", form_type="10-K", filing_date="2026-11-03",
        accession_number="0001", section="Financial Statements",
        chunk_index=0, text=text,
    )


CHUNKS = [make_chunk("Unrelated."), make_chunk(TABLE)]


def figure(id, quote, printed, source=2, name="Net income"):
    return Figure(
        id=id, name=name, period="fiscal 2026", source=source, quote=quote,
        printed=printed, unit="USD", scale="millions",
    )


INCOME = figure("income", "Net income | $132,175 | $112,010", "$132,175")
SALES = figure(
    "sales", "Total net sales | 478,834 | 416,161", "478,834",
    name="Total net sales",
)
MARGIN = Calculation(
    id="margin", label="Net margin, fiscal 2026", operation="percent_of",
    operands=["income", "sales"], years=None,
)


def plan(figures, calculations=(MARGIN,), missing=None):
    return CalculationPlan(
        figures=figures, calculations=list(calculations), missing=missing
    )


def test_code_computes_the_result_and_cites_the_inputs(monkeypatch):
    monkeypatch.setattr(
        quant_generator, "generate_structured",
        lambda *_: plan([INCOME, SALES]),
    )
    answer = QuantGenerator().generate("Net margin?", CHUNKS)
    assert answer.text == (
        "- **Net margin, fiscal 2026: 27.6%** = "
        "Net income (fiscal 2026) $132,175 million [1] ÷ "
        "Total net sales (fiscal 2026) $478,834 million [1]"
    )
    assert [c.text for c in answer.citations] == [TABLE]


@pytest.mark.parametrize("bad", [
    figure("income", "Net income | $999,999", "$999,999"),
    figure("income", "Net income | $132,175 | $112,010", "$132,176"),
    figure("income", "Net income | $132,175 | $112,010", "32,175"),
    figure("income", "Net income | $132,175 | $112,010", "$132"),
    figure("income", "Net income | $132,175 | $112,010", "$132,175", source=1),
    figure("income", "Net income | $132,175 | $112,010", "$132,175", source=9),
    figure("income", "", ""),
])
def test_figures_that_are_not_in_the_source_are_not_used(bad):
    assert run_plan(plan([bad, SALES]), CHUNKS) == []


def test_a_loss_copied_without_brackets_stays_negative():
    row = "Other income/(expense), net | 1,174 | (321)"
    change = Calculation(
        id="c", label="Change", operation="change", operands=["new", "old"],
        years=None,
    )
    lines = run_plan(
        plan([figure("new", row, "1,174"), figure("old", row, "321")],
             [change]),
        CHUNKS,
    )
    assert "up $1,495 million" in lines[0]


def test_results_can_feed_later_calculations():
    half = Calculation(
        id="d", label="Margin change", operation="change",
        operands=["margin", "margin"], years=None,
    )
    lines = run_plan(plan([INCOME, SALES], [MARGIN, half]), CHUNKS)
    assert "Margin change: unchanged" in lines[1]


def service(calculated):
    draft = Answer(text="draft", sources=[], citations=[])
    fallback = Answer(text="fallback", sources=[], citations=[])
    return QuantService(
        SimpleNamespace(retrieve=lambda **kw: [SimpleNamespace(id=1)]),
        SimpleNamespace(
            generate=lambda query, chunks: draft if calculated else None
        ),
        SimpleNamespace(generate_answer=lambda query, chunks: fallback),
    )


@pytest.mark.parametrize("calculated, text", [
    (True, "draft"), (False, "fallback"),
])
def test_falls_back_to_a_normal_answer(calculated, text):
    answer, by_code = service(calculated).calculate(
        "AAPL", "10-K", "2026-11-03", None, "Q"
    )
    assert (answer.text, by_code) == (text, calculated)


@pytest.mark.parametrize("section, searched", [
    (None, [None, "Financial Statements", "Financial Statements"]),
    ("Business", ["Business"]),
])
def test_also_looks_up_the_main_statements(section, searched):
    quant, seen = service(True), []

    def retrieve(**kwargs):
        seen.append(kwargs["section"])
        return [SimpleNamespace(id=len(seen)), SimpleNamespace(id=1)]

    quant.retriever = SimpleNamespace(retrieve=retrieve)
    quant.quant_generator = SimpleNamespace(
        generate=lambda query, chunks: Answer(
            text="", sources=chunks, citations=[]
        )
    )
    answer, _ = quant.calculate("AAPL", "10-K", "2026-11-03", section, "Q")
    assert seen == searched
    # Found twice, used once.
    assert [c.id for c in answer.sources] == list(range(1, len(seen) + 1))


@pytest.mark.parametrize("corrected", [False, True])
def test_graph_runs_quant_then_the_checker(monkeypatch, corrected):
    monkeypatch.setattr(
        supervisor, "generate_structured",
        lambda *_: TaskPlan(tasks=[Task(agent="QUANT", question="Q")]),
    )
    verification = Verification(
        status="corrected" if corrected else "passed",
        corrections=[Correction(original="a", replacement="b", reason="c")]
        if corrected else [],
    )
    seen = {}

    def check(**kwargs):
        seen.update(kwargs)
        return kwargs["answer"], kwargs["citations"], verification

    state = build_graph(
        answer_service=None, comparison_service=None,
        citation_checker=SimpleNamespace(check=check),
        quant_service=service(True),
    ).invoke({
        "ticker": "AAPL", "form_type": "10-K", "filing_date": "2026-11-03",
        "comparison_filing_date": None, "section": None, "query": "Q",
    })
    assert [r["agent"] for r in state["results"]] == ["QUANT"]
    assert state["answer"] == "draft"
    assert "code did the arithmetic" in seen["coverage"]
    # A line the checker rewrote was not calculated by code.
    assert state["calculated"] is not corrected
