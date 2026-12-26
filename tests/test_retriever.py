from db.repositories.filing_chunk_repository import FilingChunkRepository
from embeddings.embedder import Embedder
from models.chunk import Chunk
from retrieval.vector_retriever import VectorRetriever

TARIFFS = "New tariffs and trade restrictions can raise the cost of products."


def test_retrieve_relevant_chunks(db_session):
    embedder = Embedder()
    texts = [
        "The company leases office space in several cities.",
        TARIFFS,
        "The board of directors has eight members.",
    ]
    FilingChunkRepository(db_session).save_chunks(embedder.embed_chunks([
        Chunk(
            id=f"test_{index}", ticker="TESTCO", form_type="10-K",
            filing_date="2025-01-01", accession_number="TEST_RETRIEVER",
            section="Risk Factors", chunk_index=index, text=text,
        )
        for index, text in enumerate(texts)
    ]))

    results = VectorRetriever(
        session=db_session, embedder=embedder
    ).retrieve(
        query="What risks come from tariffs?", ticker="TESTCO", top_k=2
    )

    assert len(results) == 2
    assert results[0].text == TARIFFS
