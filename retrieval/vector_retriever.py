import re
from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from common.logger import logger
from db.models.filing_chunk import FilingChunk
from embeddings.embedder import Embedder
from exceptions.custom_exceptions import DatabaseException
from retrieval.reranker import Reranker


class VectorRetriever:
    """Hybrid retriever: vector similarity + Postgres full-text search.

    Vector search finds passages with similar meaning; keyword search finds
    exact terms that embeddings handle poorly, such as a "Net income" row
    in a financial table. The two rankings are merged with reciprocal rank
    fusion (RRF).

    With a reranker, the best candidates are then scored by a cross-encoder
    and that order is fused with the search order. Fusing beats using the
    reranker's order alone, which buries some passages search ranks well.
    """

    # How many candidates each method contributes before fusion.
    CANDIDATES = 50
    # Standard RRF constant; dampens the weight of the very top ranks.
    RRF_K = 60

    # How many of the fused candidates the reranker scores.
    RERANK_CANDIDATES = 30
    # Smaller than RRF_K so a strong reranker score can move a chunk far up.
    RERANK_RRF_K = 10

    def __init__(
        self,
        session: Session,
        embedder: Embedder,
        reranker: Reranker | None = None
    ):
        self.session = session
        self.embedder = embedder
        self.reranker = reranker

    def retrieve(
        self,
        query: str,
        ticker: str | None = None,
        form_type: str | None = None,
        filing_date: str | None = None,
        section: str | None = None,
        top_k: int = 8
    ) -> list[FilingChunk]:

        base_query = self._filtered_query(
            ticker=ticker,
            form_type=form_type,
            filing_date=filing_date,
            section=section,
        )

        try:
            vector_hits = self._vector_search(base_query, query)
            keyword_hits = self._keyword_search(base_query, query)
        except Exception as exc:
            logger.exception("Could not retrieve filing chunks")
            raise DatabaseException() from exc

        chunks = self._fuse(vector_hits, keyword_hits)
        if self.reranker:
            chunks = self._rerank(query, chunks)

        return chunks[:top_k]

    def _rerank(
        self,
        query: str,
        chunks: list[FilingChunk]
    ) -> list[FilingChunk]:
        candidates = chunks[:self.RERANK_CANDIDATES]
        scores = self.reranker.score(query, [c.text for c in candidates])
        by_score = [
            candidates[i] for i in sorted(
                range(len(candidates)), key=lambda i: scores[i], reverse=True
            )
        ]

        return (
            self._fuse(candidates, by_score, k=self.RERANK_RRF_K)
            + chunks[self.RERANK_CANDIDATES:]
        )

    def _filtered_query(
        self,
        ticker: str | None,
        form_type: str | None,
        filing_date: str | None,
        section: str | None,
    ):
        db_query = self.session.query(FilingChunk)

        if ticker:
            db_query = db_query.filter(FilingChunk.ticker == ticker)

        if form_type:
            db_query = db_query.filter(FilingChunk.form_type == form_type)

        if filing_date:
            db_query = db_query.filter(
                FilingChunk.filing_date == datetime.strptime(
                    filing_date, "%Y-%m-%d"
                ).date()
            )

        if section:
            db_query = db_query.filter(FilingChunk.section == section)

        return db_query

    def _vector_search(self, base_query, query: str) -> list[FilingChunk]:
        query_embedding = self.embedder.embed_query(query)

        return (
            base_query
            .order_by(FilingChunk.embedding.cosine_distance(query_embedding))
            .limit(self.CANDIDATES)
            .all()
        )

    def _keyword_search(self, base_query, query: str) -> list[FilingChunk]:
        document = func.to_tsvector("english", FilingChunk.text)

        # All terms first (precise); if that finds too little, any term.
        strict = func.websearch_to_tsquery("english", query)
        results = self._run_keyword_query(base_query, document, strict)

        if len(results) < self.CANDIDATES:
            terms = re.findall(r"[A-Za-z0-9]{3,}", query)
            if terms:
                loose = func.websearch_to_tsquery("english", " OR ".join(terms))
                seen = {chunk.id for chunk in results}
                for chunk in self._run_keyword_query(base_query, document, loose):
                    if chunk.id not in seen:
                        results.append(chunk)
                        seen.add(chunk.id)

        return results[:self.CANDIDATES]

    def _run_keyword_query(self, base_query, document, ts_query):
        return (
            base_query
            .filter(document.op("@@")(ts_query))
            .order_by(func.ts_rank_cd(document, ts_query).desc())
            .limit(self.CANDIDATES)
            .all()
        )

    def _fuse(
        self,
        *rankings: list[FilingChunk],
        k: int = RRF_K
    ) -> list[FilingChunk]:
        scores: dict[int, float] = {}
        chunks: dict[int, FilingChunk] = {}

        for ranking in rankings:
            for rank, chunk in enumerate(ranking):
                chunks[chunk.id] = chunk
                scores[chunk.id] = (
                    scores.get(chunk.id, 0.0) + 1.0 / (k + rank + 1)
                )

        ordered = sorted(scores, key=scores.get, reverse=True)
        return [chunks[chunk_id] for chunk_id in ordered]
