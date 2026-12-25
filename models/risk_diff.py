from dataclasses import dataclass, field

from db.models.filing_chunk import FilingChunk
from schema.schema import Citation


@dataclass
class RiskDiff:
    text: str
    # One per changed paragraph, from either filing.
    sources: list[FilingChunk]
    citations: list[Citation] = field(default_factory=list)
