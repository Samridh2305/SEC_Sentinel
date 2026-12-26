"""Numbered sources: shown to the model, cited by it, returned to the user."""
import re

from db.models.filing_chunk import FilingChunk
from schema.schema import Citation

# Added to the rules of every prompt that uses numbered sources.
CITATION_RULES = """
Citing sources:
- Every source has an id. Put the id in square brackets right after each fact
  it supports, such as "Revenue was $5 million [3]."
- Cite only sources that state the fact. For several, write [3][7]. For a
  figure you calculated, cite the sources of its inputs.
- Do not cite anything when you say that information is missing.
- Never write about source ids in any other way; readers see them renumbered.
"""

# [3] as well as [3, 7], which models sometimes write instead of [3][7].
_MARKER = re.compile(r"\[(\d{1,3}(?:\s*,\s*\d{1,3})*)\]")


def format_sources(
    chunks: list[FilingChunk], first_id: int = 1, label_filing: bool = False
) -> str:
    def filing(chunk):
        if not label_filing:
            return ""
        return (
            f' filing="{chunk.ticker} {chunk.form_type} '
            f'filed {chunk.filing_date}"'
        )

    return "\n\n".join(
        f'<source id="{number}"{filing(chunk)} section="{chunk.section}">\n'
        f"{chunk.text}\n</source>"
        for number, chunk in enumerate(chunks, start=first_id)
    )


def resolve_citations(
    text: str, chunks: list[FilingChunk]
) -> tuple[str, list[Citation]]:
    """Renumber the markers in reading order and look up their sources.

    `chunks` must be in the order the ids were given to the model. Ids that
    do not exist are removed, so every marker left leads to a real passage.
    """
    numbers: dict[int, int] = {}

    def renumber(match: re.Match) -> str:
        markers = []
        for source_id in map(int, match[1].split(",")):
            if 1 <= source_id <= len(chunks):
                number = numbers.setdefault(source_id, len(numbers) + 1)
                marker = f"[{number}]"
                if marker not in markers:
                    markers.append(marker)
        return "".join(markers)

    text = _MARKER.sub(renumber, text)
    citations = [
        Citation(
            number=number,
            ticker=chunk.ticker,
            form_type=chunk.form_type,
            filing_date=chunk.filing_date,
            accession_number=chunk.accession_number,
            section=chunk.section,
            chunk_index=chunk.chunk_index,
            text=chunk.text,
        )
        for source_id, number in numbers.items()
        for chunk in [chunks[source_id - 1]]
    ]
    return text, citations


def merge_answers(
    parts: list[tuple[str, list[Citation]]]
) -> tuple[str, list[Citation]]:
    """Join answers that each count from [1]; a shared passage gets one id."""
    ids: dict[tuple, int] = {}
    passages: list[Citation] = []
    texts = []

    for text, citations in parts:
        shared = {}
        for citation in citations:
            key = (
                citation.accession_number, citation.section,
                citation.chunk_index, citation.text,
            )
            if key not in ids:
                passages.append(citation)
                ids[key] = len(passages)
            shared[citation.number] = ids[key]
        texts.append(_MARKER.sub(
            lambda match: "".join(
                f"[{shared[number]}]"
                for number in map(int, match[1].split(","))
                if number in shared
            ),
            text,
        ))

    return resolve_citations("\n\n".join(texts), passages)


def strip_citations(text: str) -> str:
    return re.sub(rf"\s*{_MARKER.pattern}", "", text)
