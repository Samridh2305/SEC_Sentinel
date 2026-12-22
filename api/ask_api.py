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
from retrieval.reranker import get_reranker
from retrieval.vector_retriever import VectorRetriever
from schema.schema import (
    AnswerRequest,
    AnswerResponse
)
from services.answer_service import AnswerService
from services.comparison_service import ComparisonService

router = APIRouter(
    tags=["AI"]
)

# Embedding

embedder = Embedder()

reranker = get_reranker()

answer_generator = AnswerGenerator()

comparison_generator = ComparisonGenerator()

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
        citation_checker=citation_checker
    )
    result = graph.invoke(
        {
            "ticker": request.ticker,
            "form_type": request.form_type,
            "filing_date": request.filing_date,
            "comparison_filing_date": request.comparison_filing_date,
            "section": request.section,
            "query": request.query,

            "route": None,
            "answer": None,
            "citations": None,
            "sources": None,
            "verification": None
        }
    )

    return AnswerResponse(
        answer=result["answer"],
        citations=result["citations"],
        verification=result["verification"]
    )
