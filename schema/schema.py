from datetime import date
from typing import (
    Literal,
    Optional
)

from pydantic import BaseModel


class AnswerRequest(BaseModel):
    ticker: str
    form_type: str
    filing_date: str
    comparison_filing_date: str | None = None
    query: str
    section: str | None = None


class Citation(BaseModel):
    """The filing passage behind a [number] marker in an answer."""
    number: int
    ticker: str
    form_type: str
    filing_date: date
    accession_number: str
    section: str
    chunk_index: int
    text: str


class Correction(BaseModel):
    original: str
    replacement: str
    reason: str


class Verification(BaseModel):
    """What the citation checker did with an answer."""
    status: Literal["passed", "corrected", "unchecked"]
    corrections: list[Correction] = []


class DiffStats(BaseModel):
    """Exact paragraph counts from comparing two Risk Factors sections."""
    previous_filing_date: str
    current_filing_date: str
    added: int
    removed: int
    modified: int
    unchanged: int


class AnswerResponse(BaseModel):
    answer: str
    citations: list[Citation] = []
    verification: Verification | None = None
    risk_diff: DiffStats | None = None
    # True when code, not the model, did the arithmetic in the answer.
    calculated: bool = False


class ComparisonRequest(BaseModel):
    ticker: str
    form_type: str
    filing_date: str
    comparison_filing_date: str | None = None
    section: str | None = None
    query: str


class ComparisonResponse(BaseModel):
    comparison: str
    citations: list[Citation] = []


class FilingDownloadRequest(BaseModel):
    ticker: str
    form_type: str
    filing_date: str | None = None


class FilingInfo(BaseModel):
    form_type: str
    filing_date: str
    accession_number: str
    primary_document: str


class FilingDownloadResponse(BaseModel):
    ticker: str
    form_type: str
    filing_date: str
    accession_number: str
    chunks_created: int
    message: str


class FilingItem(BaseModel):
    filing_date: date
    accession_number: str


class FilingResponse(BaseModel):
    ticker: str
    form_type: str
    filings: list[FilingItem]


class IngestionJobResponse(BaseModel):
    job_id: str
    status: str
    ticker: str
    form_type: str
    requested_filing_date: str | None
    accession_number: str | None = None
    chunks_created: int | None = None
    error_message: str | None = None


class CompanyResponse(BaseModel):
    company: str
    ticker: str
    cik: str


class Task(BaseModel):
    """One part of the user's question and the agent that answers it."""
    agent: Literal["ANSWER", "COMPARISON", "RISK_DIFF", "QUANT"]
    question: str


class TaskPlan(BaseModel):
    tasks: list[Task]


class QuantFinding(BaseModel):
    metric: str
    previous_value: Optional[float] = None
    current_value: Optional[float] = None
    unit: Optional[str] = None

    absolute_change: Optional[float] = None
    percentage_change: Optional[float] = None

    calculation: Optional[str] = None

    previous_evidence: Optional[str] = None
    current_evidence: Optional[str] = None
