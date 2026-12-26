from typing import NotRequired, TypedDict

from schema.schema import Citation, DiffStats, Task, Verification


class AgentState(TypedDict):
    # The request
    ticker: str
    form_type: str
    filing_date: str
    comparison_filing_date: str | None
    section: str | None
    query: str

    # The supervisor's plan, the task being worked on, and finished tasks
    tasks: NotRequired[list[Task]]
    draft: NotRequired[dict]
    results: NotRequired[list[dict]]

    # The combined answer
    answer: NotRequired[str]
    citations: NotRequired[list[Citation]]
    verification: NotRequired[Verification | None]
    risk_diff: NotRequired[DiffStats | None]
    calculated: NotRequired[bool]
