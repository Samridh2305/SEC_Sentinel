from db.models.filing_chunk import FilingChunk
from generation.answer_generator import AnswerGenerator
from generation.quant_generator import QuantGenerator
from models.answer import Answer
from retrieval.vector_retriever import VectorRetriever
from services.comparison_service import ComparisonService


class QuantService:
    """Answers questions that need arithmetic on a filing's figures."""

    CHUNKS_PER_FILING = 8

    # Questions name results ("current ratio", "CAGR") that filings do not
    # print, so searching for the question can miss the tables behind them.
    STATEMENTS_SECTION = "Financial Statements"
    STATEMENT_QUERIES = (
        "income statement: total revenue, net sales, operating income, "
        "net income, earnings per share",
        "balance sheet: total current assets, total current liabilities, "
        "total assets, total liabilities",
    )
    CHUNKS_PER_STATEMENT = 2

    def __init__(
        self,
        retriever: VectorRetriever,
        quant_generator: QuantGenerator,
        answer_generator: AnswerGenerator,
    ):
        self.retriever = retriever
        self.quant_generator = quant_generator
        self.answer_generator = answer_generator

    def calculate(
        self,
        ticker: str,
        form_type: str,
        filing_date: str,
        section: str | None,
        query: str,
        comparison_filing_date: str | None = None,
    ) -> tuple[Answer, bool]:
        """The answer, and whether code calculated it."""
        # One filing usually shows earlier periods too; a second one is
        # searched only when the user picked it.
        dates = [filing_date]
        if comparison_filing_date:
            ComparisonService._validate_comparison_dates(
                filing_date=filing_date,
                comparison_filing_date=comparison_filing_date,
            )
            dates.append(comparison_filing_date)

        chunks = [
            chunk
            for date in dates
            for chunk in self._find_figures(
                query, section,
                ticker=ticker, form_type=form_type, filing_date=date,
            )
        ]

        answer = self.quant_generator.generate(query, chunks)
        if answer:
            return answer, True
        return self.answer_generator.generate_answer(query, chunks), False

    def _find_figures(
        self, query: str, section: str | None, **filing
    ) -> list[FilingChunk]:
        chunks = self.retriever.retrieve(
            query=query, section=section,
            top_k=self.CHUNKS_PER_FILING, **filing,
        )
        # A section the user picked is a limit on where to look.
        if section in (None, self.STATEMENTS_SECTION):
            for statement in self.STATEMENT_QUERIES:
                chunks = chunks + self.retriever.retrieve(
                    query=statement, section=self.STATEMENTS_SECTION,
                    top_k=self.CHUNKS_PER_STATEMENT, **filing,
                )
        return list({chunk.id: chunk for chunk in chunks}.values())
