from dataclasses import dataclass, field

from db.models.filing_chunk import FilingChunk
from schema.schema import Citation


@dataclass
class Answer:

    text: str

    sources: list[FilingChunk]

    citations: list[Citation] = field(default_factory=list)
