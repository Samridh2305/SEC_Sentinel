from types import SimpleNamespace

import pytest

from exceptions.custom_exceptions import NotFoundException
from generation import comparison_generator
from services.comparison_service import ComparisonService


def make_chunk(date, text):
    return SimpleNamespace(
        ticker="AAPL", form_type="10-K", filing_date=date,
        section="Business", chunk_index=7, text=text,
        accession_number="0001",
    )


@pytest.fixture
def prompt_for(monkeypatch):
    monkeypatch.setattr(
        comparison_generator, "generate_text",
        lambda llm, system, prompt: prompt,
    )

    def build(section):
        return comparison_generator.ComparisonGenerator().generate_comparison(
            query="What changed?", section=section,
            previous_chunks=[make_chunk("2025-10-31", "old text")],
            current_chunks=[make_chunk("2026-11-03", "new text")],
        ).text

    return build


def test_filings_are_labelled_and_sources_have_unique_ids(prompt_for):
    prompt = prompt_for(None)
    previous, current = prompt.split("<current_filing")
    assert "filed 2025-10-31" in previous and "old text" in previous
    assert "filed 2026-11-03" in current and "new text" in current
    assert 'id="1"' in previous and 'id="2"' in current


def test_only_a_full_section_allows_new_and_removed(prompt_for):
    assert "only excerpts" in prompt_for(None)
    assert 'complete "Business" section' in prompt_for("Business")


def test_section_missing_from_the_previous_filing_is_not_found():
    repository = SimpleNamespace(
        get_previous_filing=lambda **_: {"filing_date": "2025-10-31"},
        get_chunks=lambda **_: [],
    )
    service = ComparisonService(repository, comparison_generator=None)
    with pytest.raises(NotFoundException):
        service.compare("AAPL", "10-K", "2026-11-03", "New Section", "Q")
