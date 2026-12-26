from types import SimpleNamespace

import pytest

from agents import citation_checker, supervisor
from agents.citation_checker import (
    NOTHING_LEFT,
    CitationChecker,
    LineCorrections,
)
from agents.graph import build_graph
from exceptions.custom_exceptions import ServiceException
from generation.citations import resolve_citations
from schema.schema import Task, TaskPlan

SOURCES = [
    SimpleNamespace(
        ticker="META", form_type="10-Q", filing_date="2026-07-30",
        accession_number="0001", section="MD&A", chunk_index=i,
        text=f"passage {i}",
    )
    for i in (1, 2, 3)
]
# The model cited passage 3 first, so it becomes [1]; passage 1 becomes [2].
ANSWER, CITATIONS = resolve_citations(
    "Revenue rose [3].\n\n- Costs fell [1].\n- Income was $5 [3].", SOURCES
)


@pytest.fixture
def check(monkeypatch):
    def run(*corrections, fail=False):
        def fake(llm, schema, system, prompt):
            run.prompt = prompt
            if fail:
                raise ServiceException()
            return LineCorrections(corrections=[
                {"line": line, "replacement": text, "reason": "because"}
                for line, text in corrections
            ])

        monkeypatch.setattr(citation_checker, "generate_structured", fake)
        return CitationChecker().check("Q", ANSWER, CITATIONS, SOURCES)

    return run


def test_a_right_answer_is_untouched(check):
    assert check()[:2] == (ANSWER, CITATIONS)
    assert check()[2].status == "passed"


def test_source_ids_match_the_markers_in_the_answer(check):
    check()
    prompt = check.prompt
    assert prompt.index("passage 3") < prompt.index("passage 1")
    assert prompt.index("passage 1") < prompt.index("passage 2")


def test_only_the_wrong_line_changes_and_can_cite_a_new_source(check):
    text, citations, result = check((3, "- Costs rose [3]."))
    assert text == "Revenue rose [1].\n\n- Costs rose [2].\n- Income was $5 [1]."
    assert [c.text for c in citations] == ["passage 3", "passage 2"]
    assert result.status == "corrected"
    assert result.corrections[0].original == "- Costs fell."


def test_a_line_can_be_deleted(check):
    text, citations, _ = check((3, ""))
    assert "Costs" not in text
    assert [c.text for c in citations] == ["passage 3"]


def test_marker_fixes_are_not_reported_as_corrections(check):
    text, _, result = check((4, "- Income was $5 [2]."))
    assert text.endswith("Income was $5 [2].")
    assert result.status == "passed" and result.corrections == []


def test_unknown_and_blank_lines_are_ignored(check):
    assert check((99, "x"), (0, "x"), (2, "x"))[0] == ANSWER


def test_deleting_everything_leaves_an_explanation(check):
    text, citations, _ = check((1, ""), (3, ""), (4, ""))
    assert text == NOTHING_LEFT and citations == []


def test_a_failed_check_returns_the_draft_as_unchecked(check):
    text, _, result = check(fail=True)
    assert text == ANSWER and result.status == "unchecked"


@pytest.mark.parametrize("route", ["ANSWER", "COMPARISON"])
def test_graph_checks_both_kinds_of_answer(monkeypatch, route):
    monkeypatch.setattr(
        supervisor, "generate_structured",
        lambda *_: TaskPlan(tasks=[Task(agent=route, question="Q")]),
    )
    draft = SimpleNamespace(
        text="draft", citations=[], sources=["s"],
        previous_sources=["s"], current_sources=[],
    )
    checker = SimpleNamespace(
        check=lambda **kw: (kw["answer"] + " checked", [], kw["sources"])
    )
    graph = build_graph(
        SimpleNamespace(answer=lambda **_: draft),
        SimpleNamespace(compare=lambda **_: draft),
        checker,
    )
    state = graph.invoke({
        "ticker": "A", "form_type": "10-K", "filing_date": "2026-01-01",
        "comparison_filing_date": None, "section": None, "query": "Q",
    })
    assert state["answer"] == "draft checked"
    assert state["verification"] == ["s"]
