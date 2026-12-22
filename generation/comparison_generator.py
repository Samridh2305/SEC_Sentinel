from db.models.filing_chunk import FilingChunk
from generation.citations import (
    CITATION_RULES,
    format_sources,
    resolve_citations
)
from generation.llm import APP_MODEL, build_chat_model, generate_text
from models.comparision import Comparison
from prompts.comparision_prompt import (
    COMPARISON_SYSTEM_PROMPT,
    COMPARISON_PROMPT,
    EXCERPTS_COVERAGE,
    FULL_SECTION_COVERAGE
)


class ComparisonGenerator:

    def __init__(
        self,
        model: str = APP_MODEL
    ):

        self.llm = build_chat_model(model)


    def generate_comparison(
        self,
        query: str,
        section:str | None,
        previous_chunks: list[FilingChunk],
        current_chunks: list[FilingChunk],
    ) -> Comparison:

        coverage = (
            FULL_SECTION_COVERAGE.format(section=section)
            if section else EXCERPTS_COVERAGE
        )

        user_prompt = COMPARISON_PROMPT.format(
            coverage=coverage,
            previous_filing=self._describe(previous_chunks[0]),
            previous_context=format_sources(previous_chunks),
            current_filing=self._describe(current_chunks[0]),
            # Ids continue, so each id means one passage across both filings.
            current_context=format_sources(
                current_chunks, first_id=len(previous_chunks) + 1
            ),
            query=query
        )

        text, citations = resolve_citations(
            generate_text(
                self.llm,
                COMPARISON_SYSTEM_PROMPT + CITATION_RULES,
                user_prompt
            ),
            previous_chunks + current_chunks
        )

        return Comparison(
            text=text,
            previous_sources=previous_chunks,
            current_sources=current_chunks,
            citations=citations
        )

    @staticmethod
    def _describe(chunk: FilingChunk) -> str:
        return f"{chunk.ticker} {chunk.form_type} filed {chunk.filing_date}"
