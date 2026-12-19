from functools import lru_cache
from threading import Lock

from sentence_transformers import CrossEncoder

from common.logger import logger
from exceptions.custom_exceptions import ProcessingException


class Reranker:
    """Scores how well each passage answers a query.

    Unlike embeddings, which are computed for the query and the passage
    separately, a cross-encoder reads both together. That is more accurate
    but too slow for a whole filing, so it only sees the best candidates.
    """

    def __init__(
        self,
        model_name: str = "BAAI/bge-reranker-base"
    ):
        self.model = CrossEncoder(model_name, max_length=512)
        # API requests run in threads and share this model.
        self._lock = Lock()

    def score(self, query: str, texts: list[str]) -> list[float]:
        if not texts:
            return []

        try:
            with self._lock:
                scores = self.model.predict(
                    [(query, text) for text in texts],
                    show_progress_bar=False,
                )
        except Exception as exc:
            logger.exception("Could not rerank filing chunks")
            raise ProcessingException("Could not rerank filing chunks.") from exc

        return [float(score) for score in scores]


@lru_cache(maxsize=1)
def get_reranker() -> Reranker:
    """The shared reranker; the model (about 1 GB) is loaded only once."""
    return Reranker()
