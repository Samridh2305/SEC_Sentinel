from types import SimpleNamespace

from generation import comparison_generator
from generation.comparison_generator import ComparisonGenerator
from models.comparision import Comparison


def make_chunk(filing_date, text):
    return SimpleNamespace(
        ticker="AAPL", form_type="10-K", filing_date=filing_date,
        accession_number=filing_date, section="Risk Factors",
        chunk_index=0, text=text,
    )


def test_generate_comparison(monkeypatch):
    previous = [make_chunk("2025-10-31", "Tariffs may rise.")]
    current = [make_chunk("2026-11-03", "Tariffs have risen.")]

    def fake_claude(llm, system, prompt):
        assert "Tariffs may rise." in prompt
        assert "Tariffs have risen." in prompt
        return "Tariffs rose [2]; before, they might [1]."

    monkeypatch.setattr(comparison_generator, "generate_text", fake_claude)

    comparison = ComparisonGenerator().generate_comparison(
        query="What changed about tariffs?",
        section=None,
        previous_chunks=previous,
        current_chunks=current,
    )

    assert isinstance(comparison, Comparison)
    assert comparison.text == "Tariffs rose [1]; before, they might [2]."
    assert comparison.previous_sources == previous
    assert comparison.current_sources == current
    assert [c.text for c in comparison.citations] == [
        "Tariffs have risen.", "Tariffs may rise."
    ]
