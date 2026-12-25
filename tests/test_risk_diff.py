from types import SimpleNamespace

import pytest

from agents import nodes
from analysis.section_diff import diff_paragraphs, rebuild_paragraphs
from generation import risk_diff_generator
from generation.risk_diff_generator import NO_CHANGES, RiskDiffGenerator


def paragraphs(date, *texts):
    chunk = SimpleNamespace(
        ticker="AAPL", form_type="10-K", filing_date=date,
        accession_number=date, section="Risk Factors", chunk_index=0,
        text="\n\n".join(texts),
    )
    return rebuild_paragraphs([chunk])


def test_every_changed_paragraph_is_its_own_source(monkeypatch):
    diff = diff_paragraphs(
        paragraphs("2025-01-01", "Same.", "Tariffs may rise.", "Litigation costs."),
        paragraphs("2026-01-01", "Same.", "Tariffs may rise a lot.", "Data centers."),
    )

    def fake(llm, system, prompt):
        fake.prompt = prompt
        return "Tariff text was expanded [3] and a risk added [4]."

    monkeypatch.setattr(risk_diff_generator, "generate_text", fake)
    result = RiskDiffGenerator().generate("Q", diff, "AAPL a", "AAPL b")

    # Removed text stays where it was, so it comes first here.
    assert '<change type="removed" previous_source="1">' in fake.prompt
    assert 'type="modified" previous_source="2" current_source="3"' in fake.prompt
    assert '<change type="added" current_source="4">' in fake.prompt
    assert [s.text for s in result.sources] == [
        "Litigation costs.", "Tariffs may rise.", "Tariffs may rise a lot.",
        "Data centers.",
    ]
    assert result.text == "Tariff text was expanded [1] and a risk added [2]."
    assert [str(c.filing_date) for c in result.citations] == ["2026-01-01"] * 2


def test_no_changes_needs_no_model(monkeypatch):
    monkeypatch.setattr(risk_diff_generator, "generate_text", None)
    diff = diff_paragraphs(paragraphs("2025-01-01", "Same."), paragraphs("2026-01-01", "Same."))
    assert RiskDiffGenerator().generate("Q", diff, "a", "b").text == NO_CHANGES


@pytest.mark.parametrize("state, model_route, expected", [
    ({"section": "Risk Factors", "comparison_filing_date": "x"}, None, "RISK_DIFF"),
    ({"section": "Business", "comparison_filing_date": "x"}, None, "COMPARISON"),
    ({"section": "Cybersecurity"}, "RISK_DIFF", "COMPARISON"),
    ({"section": None, "comparison_filing_date": "x"}, "ANSWER", "COMPARISON"),
    ({"section": None}, "RISK_DIFF", "RISK_DIFF"),
    ({"section": None}, "ANSWER", "ANSWER"),
])
def test_router(monkeypatch, state, model_route, expected):
    def fake(*_):
        assert model_route, "the model should not be asked"
        return SimpleNamespace(route=model_route)

    monkeypatch.setattr(nodes, "generate_structured", fake)
    assert nodes.router_node({"query": "Q", **state})["route"] == expected
