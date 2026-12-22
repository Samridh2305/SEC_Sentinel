from datetime import datetime

from db.models.filing_chunk import FilingChunk
from db.repositories.filing_chunk_repository import FilingChunkRepository
from retrieval.vector_retriever import VectorRetriever
from exceptions.custom_exceptions import BadRequestException, NotFoundException
from generation.comparison_generator import ComparisonGenerator


class ComparisonService:

    # Without a section, send only the chunks most relevant to the question
    # from each filing instead of both entire filings (~110k tokens).
    CHUNKS_PER_FILING = 15

    def __init__(
            self,
            repository: FilingChunkRepository,
            comparison_generator: ComparisonGenerator,
            retriever: VectorRetriever | None = None,
    ):
        self.repository = repository
        self.comparison_generator = comparison_generator
        self.retriever = retriever

    def _load_chunks(
            self,
            ticker: str,
            form_type: str,
            filing_date: str,
            section: str | None,
            query: str,
    ) -> list[FilingChunk]:
        # A chosen section is compared in full; it is small and the user
        # asked for that whole section.
        if section or self.retriever is None:
            return self.repository.get_chunks(
                ticker=ticker,
                form_type=form_type,
                filing_date=filing_date,
                section=section,
            )

        chunks = self.retriever.retrieve(
            query=query,
            ticker=ticker,
            form_type=form_type,
            filing_date=filing_date,
            top_k=self.CHUNKS_PER_FILING,
        )
        # Present them in reading order, not relevance order.
        return sorted(chunks, key=lambda chunk: chunk.id)

    def compare(
            self,
            ticker: str,
            form_type: str,
            filing_date: str,
            section: str | None,
            query: str,
            comparison_filing_date: str | None = None,
    ):
        if comparison_filing_date:
            self._validate_comparison_dates(
                filing_date=filing_date,
                comparison_filing_date=comparison_filing_date,
            )
            previous_chunks = self._load_chunks(
                ticker=ticker,
                form_type=form_type,
                filing_date=comparison_filing_date,
                section=section,
                query=query,
            )
        else:
            previous_filing = self.repository.get_previous_filing(
                ticker=ticker,
                form_type=form_type,
                filing_date=filing_date,
            )
            if previous_filing is None:
                raise NotFoundException("No previous filing found.")
            previous_chunks = self._load_chunks(
                ticker=ticker,
                form_type=form_type,
                filing_date=str(previous_filing["filing_date"]),
                section=section,
                query=query,
            )

        # Also covers a section that only the current filing has.
        if not previous_chunks:
            raise NotFoundException(
                "The previous filing, or the selected section in it, "
                "was not found."
            )

        current_chunks = self._load_chunks(
            ticker=ticker,
            form_type=form_type,
            filing_date=filing_date,
            section=section,
            query=query,
        )
        if not current_chunks:
            raise NotFoundException("The selected current filing was not found.")

        return self.comparison_generator.generate_comparison(
            query=query,
            section=section,
            previous_chunks=previous_chunks,
            current_chunks=current_chunks
        )

    @staticmethod
    def _validate_comparison_dates(
            filing_date: str,
            comparison_filing_date: str,
    ) -> None:
        try:
            current_date = datetime.strptime(filing_date, "%Y-%m-%d").date()
            comparison_date = datetime.strptime(
                comparison_filing_date, "%Y-%m-%d"
            ).date()
        except ValueError as exc:
            raise BadRequestException("Dates must use YYYY-MM-DD format.") from exc

        if comparison_date >= current_date:
            raise BadRequestException(
                "The comparison filing date must be earlier than the current filing date."
            )
