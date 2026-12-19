from types import SimpleNamespace

from retrieval.vector_retriever import VectorRetriever


class StubReranker:
    def __init__(self, scores):
        self.scores = scores
        self.seen = []

    def score(self, query, texts):
        self.seen = texts
        return [self.scores.get(text, 0.0) for text in texts]


def make_chunks(count):
    return [SimpleNamespace(id=i, text=f"chunk {i}") for i in range(count)]


def rerank(chunks, scores):
    reranker = StubReranker(scores)
    retriever = VectorRetriever(
        session=None, embedder=None, reranker=reranker
    )
    return retriever._rerank("question", chunks), reranker


def test_low_candidate_the_reranker_likes_moves_up():
    chunks = make_chunks(30)
    ranked, _ = rerank(chunks, {"chunk 19": 1.0})
    assert chunks[19] in ranked[:8]


def test_top_search_hit_survives_a_bad_reranker_score():
    chunks = make_chunks(30)
    ranked, _ = rerank(chunks, {"chunk 0": -1.0})
    assert chunks[0] in ranked[:8]


def test_only_the_best_candidates_are_scored_and_none_are_lost():
    chunks = make_chunks(VectorRetriever.RERANK_CANDIDATES + 10)
    ranked, reranker = rerank(chunks, {})
    assert len(reranker.seen) == VectorRetriever.RERANK_CANDIDATES
    assert sorted(c.id for c in ranked) == [c.id for c in chunks]
    assert ranked[-10:] == chunks[-10:]
