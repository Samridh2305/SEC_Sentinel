from types import SimpleNamespace

from analysis.section_diff import (
    diff_paragraphs,
    rebuild_paragraphs,
    word_diff,
)


def chunks(*texts):
    return [
        SimpleNamespace(text=text, chunk_index=index)
        for index, text in enumerate(texts)
    ]


def paragraphs(*texts):
    return rebuild_paragraphs(chunks("\n\n".join(texts)))


def test_rebuild_removes_the_overlap_between_chunks():
    result = rebuild_paragraphs(chunks(
        "Heading\n\nFirst risk paragraph.",
        "First risk paragraph.\n\nSecond paragraph.",
    ))
    assert [p.text for p in result] == [
        "Heading", "First risk paragraph.", "Second paragraph."
    ]
    assert [p.chunk.chunk_index for p in result] == [0, 0, 1]


def test_rebuild_joins_a_paragraph_cut_by_a_page_break():
    result = rebuild_paragraphs(chunks("Risks of the sort\n\nthat continue."))
    assert [p.text for p in result] == ["Risks of the sort that continue."]


def test_identical_sections_have_no_changes():
    diff = diff_paragraphs(paragraphs("A one.", "B two."), paragraphs("A one.", "B two."))
    assert diff.changes == [] and diff.unchanged == 2


def test_added_removed_and_reworded_paragraphs():
    diff = diff_paragraphs(
        paragraphs("Same.", "Tariffs may rise on imports.", "Litigation costs."),
        paragraphs("Same.", "Tariffs may rise sharply on imports.", "Data centers."),
    )
    marked = {c.kind: c.marked_text for c in diff.changes}
    assert sorted(marked) == ["added", "modified", "removed"]
    assert "{+sharply+}" in marked["modified"]
    assert marked["added"] == "{+Data centers.+}"
    assert marked["removed"] == "[-Litigation costs.-]"


A = "Alpha risks can hurt our business results."
B = "Beta risks can also hurt our business results."
C = "Gamma risks are discussed in the next section."


def test_moved_paragraphs_and_sentences_are_not_changes():
    diff = diff_paragraphs(
        paragraphs(A, f"{B} {C}"),
        paragraphs(B, C, A),
    )
    assert diff.changes == []
    assert diff.unchanged + diff.moved == 3


def test_only_new_sentences_of_an_added_paragraph_are_marked():
    diff = diff_paragraphs(
        paragraphs(A),
        paragraphs("Unrelated text entirely.", f"{A} Brand new one."),
    )
    marked = [c.marked_text for c in diff.changes]
    assert f"{A} {{+Brand new one.+}}" in marked


def test_word_diff_marks_edits_and_cuts_long_unchanged_text():
    same = " ".join(f"w{i}" for i in range(40))
    result = word_diff(f"{same} as of March 31", f"{same} as of June 30")
    assert result.startswith("…")
    assert "[-March 31-] {+June 30+}" in result


def test_word_diff_leaves_out_a_sentence_that_moved_elsewhere():
    filing = f"Costs rose. {B} {C}"
    result = word_diff(f"Costs rose. {B}", "Costs rose.", filing, filing)
    assert result == "Costs rose."


def test_word_diff_keeps_short_edits_even_if_the_words_exist_elsewhere():
    filing = "located in Asia, for final assembly; Asia, Europe"
    result = word_diff(
        "located in Asia, for final assembly",
        "located in Asia for final assembly",
        filing, filing,
    )
    assert "[-Asia,-] {+Asia+}" in result
