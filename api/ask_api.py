from fastapi import (
    APIRouter,
    Depends
)
from sqlalchemy.orm import Session

from agents.citation_checker import CitationChecker
from agents.graph import build_graph
from db.database import get_db
from db.repositories.filing_chunk_repository import FilingChunkRepository
from embeddings.embedder import Embedder
from generation.answer_generator import AnswerGenerator
from generation.comparison_generator import ComparisonGenerator
from generation.quant_generator import QuantGenerator
from generation.risk_diff_generator import RiskDiffGenerator
from retrieval.reranker import get_reranker
from retrieval.vector_retriever import VectorRetriever
from schema.schema import (
    AnswerRequest,
    AnswerResponse
)
from services.answer_service import AnswerService
from services.comparison_service import ComparisonService
from services.quant_service import QuantService
from services.risk_diff_service import RiskDiffService

router = APIRouter(
    tags=["AI"]
)

# Embedding

embedder = Embedder()

reranker = get_reranker()

answer_generator = AnswerGenerator()

comparison_generator = ComparisonGenerator()

risk_diff_generator = RiskDiffGenerator()

quant_generator = QuantGenerator()

citation_checker = CitationChecker()

@router.post(
    "/ask",
    response_model=AnswerResponse
)
def ask(
    request: AnswerRequest,
    session: Session= Depends(get_db)
):
    retriever = VectorRetriever(
        session=session,
        embedder=embedder,
        reranker=reranker
    )

    # Answer service

    answer_service = AnswerService(
        retriever=retriever,
        answer_generator=answer_generator
    )

    repository = FilingChunkRepository(
        session=session
    )

    # Comparison service

    comparison_service = ComparisonService(
        repository=repository,
        comparison_generator=comparison_generator,
        retriever=retriever
    )

    graph = build_graph(
        answer_service=answer_service,
        comparison_service=comparison_service,
        citation_checker=citation_checker,
        risk_diff_service=RiskDiffService(
            repository=repository,
            generator=risk_diff_generator
        ),
        quant_service=QuantService(
            retriever=retriever,
            quant_generator=quant_generator,
            answer_generator=answer_generator
        )
    )
    result = graph.invoke(
        {
            "ticker": request.ticker,
            "form_type": request.form_type,
            "filing_date": request.filing_date,
            "comparison_filing_date": request.comparison_filing_date,
            "section": request.section,
            "query": request.query
        }
    )

    return AnswerResponse(
        answer=result["answer"],
        citations=result["citations"],
        verification=result["verification"],
        risk_diff=result["risk_diff"],
        calculated=result["calculated"]
    )
