
from analysis.section_diff import SectionDiff
from db.models.filing_chunk import FilingChunk
from generation.citations import CITATION_RULES, resolve_citations
from generation.llm import APP_MODEL, build_chat_model, generate_text
from models.risk_diff import RiskDiff
from prompts.risk_diff_prompt import RISK_DIFF_PROMPT, RISK_DIFF_SYSTEM_PROMPT

NO_CHANGES = (
    "The Risk Factors sections of the two filings are word for word the same."
)


class RiskDiffGenerator:

    def __init__(self, model: str = APP_MODEL):
        self.llm = build_chat_model(model)

    def generate(
        self,
        query: str,
        diff: SectionDiff,
        previous_filing: str,
        current_filing: str,
    ) -> RiskDiff:
        if not diff.changes:
            return RiskDiff(text=NO_CHANGES, sources=[], citations=[])

        # Each changed paragraph is one source, so a citation shows exactly
        # the paragraph, not the whole chunk it is stored in.
        sources: list[FilingChunk] = []

        def source(paragraph) -> str:
            sources.append(_paragraph_source(paragraph))
            return str(len(sources))

        blocks = []
        for change in diff.changes:
            ids = []
            if change.previous:
                ids.append(f'previous_source="{source(change.previous)}"')
            if change.current:
                ids.append(f'current_source="{source(change.current)}"')
            blocks.append(
                f'<change type="{change.kind}" {" ".join(ids)}>\n'
                f"{change.marked_text}\n</change>"
            )

        text, citations = resolve_citations(
            generate_text(
                self.llm,
                RISK_DIFF_SYSTEM_PROMPT + CITATION_RULES,
                RISK_DIFF_PROMPT.format(
                    previous_filing=previous_filing,
                    current_filing=current_filing,
                    changes="\n\n".join(blocks),
                    query=query,
                ),
            ),
            sources,
        )
        return RiskDiff(text=text, sources=sources, citations=citations)


def _paragraph_source(paragraph) -> FilingChunk:
    chunk = paragraph.chunk
    return FilingChunk(
        ticker=chunk.ticker,
        form_type=chunk.form_type,
        filing_date=chunk.filing_date,
        accession_number=chunk.accession_number,
        section=chunk.section,
        chunk_index=chunk.chunk_index,
        text=paragraph.text,
    )
