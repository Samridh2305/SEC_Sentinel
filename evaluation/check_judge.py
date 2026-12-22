"""Test the judge itself on answers with known, planted errors.

    python -m evaluation.check_judge
    python -m evaluation.check_judge --model claude-sonnet-5-5 --repeat 3

Run this after changing the judge's prompt or model. Each answer is judged
against the same chunks the app would retrieve for that golden question.
"""
import argparse
import json
import sys

from db.database import SessionLocal
from db.repositories.filing_chunk_repository import FilingChunkRepository
from embeddings.embedder import Embedder
from evaluation.judge import JUDGE_MODEL, FaithfulnessJudge, format_sources
from evaluation.run_eval import EVAL_DIR, GOLDEN_SET
from retrieval.reranker import get_reranker
from retrieval.vector_retriever import VectorRetriever
from services.answer_service import AnswerService
from services.comparison_service import ComparisonService

JUDGE_CASES = EVAL_DIR / "judge_cases.json"


class KeepChunks:
    """Stands in for the LLM generators and returns the retrieved chunks."""

    def generate_answer(self, query, chunks):
        return chunks

    def generate_comparison(
        self, query, section, previous_chunks, current_chunks
    ):
        return current_chunks + previous_chunks


def mentions(error: str | list[str], claim: str) -> bool:
    """An error is a text, or a list of texts of which any one identifies it."""
    options = [error] if isinstance(error, str) else error
    return any(option.lower() in claim.lower() for option in options)


def load_chunks(cases: list[dict], golden: dict) -> dict[str, list]:
    """The chunks the app retrieves for each golden question."""
    session = SessionLocal()
    try:
        retriever = VectorRetriever(session, Embedder(), get_reranker())
        answers = AnswerService(retriever, KeepChunks())
        comparisons = ComparisonService(
            FilingChunkRepository(session), KeepChunks(), retriever
        )
        sources = {}
        for golden_id in {case["golden_id"] for case in cases}:
            question = golden[golden_id]
            request = {
                "ticker": question["ticker"],
                "form_type": question["form_type"],
                "filing_date": question["filing_date"],
                "section": question.get("section"),
                "query": question["question"],
            }
            if question["type"] == "comparison":
                chunks = comparisons.compare(
                    **request,
                    comparison_filing_date=question.get(
                        "comparison_filing_date"
                    ),
                )
            else:
                chunks = answers.answer(**request)
            sources[golden_id] = chunks
        return sources
    finally:
        session.close()


def load_sources(cases: list[dict], golden: dict) -> dict[str, str]:
    return {
        golden_id: format_sources(chunks)
        for golden_id, chunks in load_chunks(cases, golden).items()
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--model", default=JUDGE_MODEL)
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()

    golden = {q["id"]: q for q in json.loads(GOLDEN_SET.read_text())}
    cases = json.loads(JUDGE_CASES.read_text()) * args.repeat
    sources = load_sources(cases, golden)

    verdicts = FaithfulnessJudge(args.model).judge_all([
        (golden[c["golden_id"]]["question"], c["answer"],
         sources[c["golden_id"]])
        for c in cases
    ])

    planted = caught = false_alarms = failures = 0
    for case, verdict in zip(cases, verdicts):
        if "error" in verdict:
            failures += 1
            print(f"FAILED CALL  {case['golden_id']}: {verdict['error']}")
            continue

        flagged = [claim["claim"] for claim in verdict["unsupported"]]
        planted += len(case["errors"])
        for error in case["errors"]:
            if any(mentions(error, claim) for claim in flagged):
                caught += 1
            else:
                print(f"MISSED       {case['golden_id']}: {error}")

        for claim in verdict["unsupported"]:
            if not any(mentions(e, claim["claim"]) for e in case["errors"]):
                false_alarms += 1
                print(
                    f"FALSE ALARM  {case['golden_id']}: {claim['claim']}\n"
                    f"             {claim['verdict']}: {claim['reasoning']}"
                )

    tokens = sum(v.get("tokens", 0) for v in verdicts)
    print(
        f"\n{args.model}: caught {caught}/{planted} planted errors, "
        f"{false_alarms} false alarms, {failures} failed calls, "
        f"{tokens} tokens"
    )
    return 0 if caught == planted and not (false_alarms or failures) else 1


if __name__ == "__main__":
    sys.exit(main())
