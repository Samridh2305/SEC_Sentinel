from retrieval.vector_retriever import VectorRetriever


class QuantAgent:

    def __init__(
            self,
            retriever: VectorRetriever
    ):
        self.retriever = retriever

    def run(
            self,
            question: str,
            ticker: str,
            current_filing_date: str,
            previous_filing_date: str,
            top_k: int = 5
    ):
        if current_filing_date == previous_filing_date:
            raise ValueError(
                "Current and previous filing dates must be different."
            )

        current_chunks = self.retriever.retrieve(
            query=question,
            ticker=ticker,
            filing_date=current_filing_date,
            top_k=top_k
        )

        previous_chunks = self.retriever.retrieve(
            query=question,
            ticker=ticker,
            filing_date=previous_filing_date,
            top_k=top_k
        )

        return {
            "current_chunks": current_chunks,
            "previous_chunks": previous_chunks
        }

    def extract_quant_data(
            self,
            chunks
    ):
        texts = [chunk.text for chunk in chunks]

        combined_text = "\n\n".join(texts)

        # extraction logic here

        return combined_text

    def calculate_change(
            self,
            previous: float,
            current: float):
        absolute_change = current - previous

        if previous == 0:
            percentage_change = None
        else:
            percentage_change = (absolute_change / previous) * 100

        return absolute_change, percentage_change
