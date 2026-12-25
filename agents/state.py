from typing import TypedDict

from db.models.filing_chunk import FilingChunk
from schema.schema import Citation, DiffStats, Verification


class AgentState(TypedDict):
    ticker:str
    form_type:str
    filing_date: str
    comparison_filing_date: str | None
    section: str | None
    query: str
    route: str | None
    answer: str | None
    citations: list[Citation] | None
    sources: list[FilingChunk] | None
    verification: Verification | None
    risk_diff: DiffStats | None
