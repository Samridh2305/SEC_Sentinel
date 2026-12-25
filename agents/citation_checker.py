"""Checks a drafted answer against its sources and corrects wrong lines."""
from pydantic import BaseModel

from common.logger import logger
from db.models.filing_chunk import FilingChunk
from exceptions.custom_exceptions import ServiceException
from generation.citations import (
    format_sources,
    resolve_citations,
    strip_citations,
)
from generation.llm import build_chat_model, generate_structured
from prompts.citation_checker_prompt import (
    CITATION_CHECKER_PROMPT,
    CITATION_CHECKER_SYSTEM_PROMPT,
)
from schema.schema import Citation, Correction, Verification

# Chosen with evaluation/check_citation_checker.py; Haiku missed errors.
CHECKER_MODEL = "claude-sonnet-5-5"
CHECKER_EFFORT = "medium"

NOTHING_LEFT = (
    "The selected filing text does not support a reliable answer to this "
    "question."
)


class LineCorrection(BaseModel):
    line: int
    reason: str
    replacement: str


class LineCorrections(BaseModel):
    corrections: list[LineCorrection]


class CitationChecker:

    def __init__(
        self,
        model: str = CHECKER_MODEL,
        effort: str = CHECKER_EFFORT
    ):
        self.llm = build_chat_model(model, effort=effort)

    def check(
        self,
        query: str,
        answer: str,
        citations: list[Citation],
        sources: list[FilingChunk],
        section: str | None = None,
        coverage: str | None = None,
    ) -> tuple[str, list[Citation], Verification]:
        """Returns the corrected answer, its citations and what was changed."""
        sources = self._in_marker_order(sources, citations)
        lines = answer.split("\n")

        try:
            result = generate_structured(
                self.llm,
                LineCorrections,
                CITATION_CHECKER_SYSTEM_PROMPT,
                CITATION_CHECKER_PROMPT.format(
                    coverage=coverage or (
                        f'the complete "{section}" section' if section
                        else "excerpts, not whole filings"
                    ),
                    sources=format_sources(sources, label_filing=True),
                    query=query,
                    answer="\n".join(
                        f'<line number="{number}">{line}</line>'
                        for number, line in enumerate(lines, start=1)
                        if line.strip()
                    ),
                ),
            )
        except ServiceException:
            # An unchecked answer, labelled as such, beats no answer.
            logger.warning("Citation check failed; returning the draft")
            return answer, citations, Verification(status="unchecked")

        corrections = []
        draft = list(lines)
        for correction in result.corrections:
            index = correction.line - 1
            if not 0 <= index < len(lines) or not lines[index].strip():
                logger.warning("Checker named line %s", correction.line)
                continue
            replacement = correction.replacement.strip()
            # Better markers on a line that was right are not a correction.
            if strip_citations(replacement) != strip_citations(
                draft[index].strip()
            ):
                corrections.append(Correction(
                    original=strip_citations(draft[index].strip()),
                    replacement=strip_citations(replacement),
                    reason=correction.reason,
                ))
            indent = lines[index][
                :len(lines[index]) - len(lines[index].lstrip())
            ]
            lines[index] = indent + replacement if replacement else ""

        if lines == draft:
            return answer, citations, Verification(status="passed")

        text, citations = resolve_citations(
            "\n".join(lines).strip() or NOTHING_LEFT, sources
        )
        return text, citations, Verification(
            status="corrected" if corrections else "passed",
            corrections=corrections
        )

    @staticmethod
    def _in_marker_order(
        sources: list[FilingChunk], citations: list[Citation]
    ) -> list[FilingChunk]:
        """Cited sources first, so marker [2] in the answer is source id 2.

        The others follow, so the checker can use them in a correction.
        """
        def key(item):
            # Risk diff sources are paragraphs, several from one chunk.
            return (
                item.accession_number, item.section, item.chunk_index,
                item.text,
            )

        by_key = {key(chunk): chunk for chunk in sources}
        cited = [by_key.pop(key(citation)) for citation in citations]
        return cited + list(by_key.values())
