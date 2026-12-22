from types import SimpleNamespace

from generation.citations import (
    format_sources,
    resolve_citations,
    strip_citations,
)

CHUNKS = [
    SimpleNamespace(
        ticker="AAPL", form_type="10-K", filing_date="2026-11-03",
        accession_number="0001", section="Business", chunk_index=i,
        text=f"passage {i}",
    )
    for i in (1, 2, 3)
]


def test_markers_are_renumbered_in_reading_order():
    text, citations = resolve_citations("A [3]. B [1]. C [3].", CHUNKS)
    assert text == "A [1]. B [2]. C [1]."
    assert [(c.number, c.text) for c in citations] == [
        (1, "passage 3"), (2, "passage 1")
    ]


def test_unknown_ids_are_removed():
    text, citations = resolve_citations("A [9]. B [0]. C [2].", CHUNKS)
    assert "[9]" not in text and "[0]" not in text
    assert [c.text for c in citations] == ["passage 2"]


def test_id_lists_are_split():
    text, _ = resolve_citations("A [2, 3, 9].", CHUNKS)
    assert text == "A [1][2]."


def test_other_brackets_are_left_alone():
    original = "Rule [a] and [2026] and [see note]."
    assert resolve_citations(original, CHUNKS) == (original, [])


def test_ids_can_continue_from_another_filing():
    assert 'id="4"' in format_sources(CHUNKS[:1], first_id=4)


def test_strip_citations():
    assert strip_citations("Up 15% [1][2], to $5 [3].") == "Up 15%, to $5."
