from analysis.section_diff import diff_paragraphs, rebuild_paragraphs
from db.repositories.filing_chunk_repository import FilingChunkRepository
from exceptions.custom_exceptions import NotFoundException
from generation.risk_diff_generator import RiskDiffGenerator
from schema.schema import DiffStats
from services.comparison_service import ComparisonService

RISK_FACTORS = "Risk Factors"


class RiskDiffService:
    """Compares the whole Risk Factors section of two filings."""

    def __init__(
        self,
        repository: FilingChunkRepository,
        generator: RiskDiffGenerator,
    ):
        self.repository = repository
        self.generator = generator

    def compare(
        self,
        ticker: str,
        form_type: str,
        filing_date: str,
        query: str,
        comparison_filing_date: str | None = None,
    ):
        if comparison_filing_date:
            ComparisonService._validate_comparison_dates(
                filing_date=filing_date,
                comparison_filing_date=comparison_filing_date,
            )
            previous_date = comparison_filing_date
        else:
            previous = self.repository.get_previous_filing(
                ticker=ticker, form_type=form_type, filing_date=filing_date
            )
            if previous is None:
                raise NotFoundException("No previous filing found.")
            previous_date = str(previous["filing_date"])

        filings = {}
        for date in (previous_date, filing_date):
            chunks = self.repository.get_chunks(
                ticker=ticker,
                form_type=form_type,
                filing_date=date,
                section=RISK_FACTORS,
            )
            if not chunks:
                raise NotFoundException(
                    f"The {form_type} filed {date} has no Risk Factors "
                    "section."
                )
            filings[date] = rebuild_paragraphs(chunks)

        diff = diff_paragraphs(filings[previous_date], filings[filing_date])
        result = self.generator.generate(
            query=query,
            diff=diff,
            previous_filing=f"{ticker} {form_type} filed {previous_date}",
            current_filing=f"{ticker} {form_type} filed {filing_date}",
        )
        stats = DiffStats(
            previous_filing_date=previous_date,
            current_filing_date=filing_date,
            added=diff.count("added"),
            removed=diff.count("removed"),
            modified=diff.count("modified"),
            unchanged=diff.unchanged + diff.moved,
        )
        return result, stats
