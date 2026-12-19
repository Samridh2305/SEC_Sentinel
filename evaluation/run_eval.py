"""Run the golden questions through the real agent graph and score each stage.

    python -m evaluation.run_eval                    full run (paid LLM calls)
    python -m evaluation.run_eval --retrieval-only   search only, free
    python -m evaluation.run_eval --only meta        ids containing "meta"
    python -m evaluation.run_eval --no-reranker      switch the reranker off
    python -m evaluation.run_eval --save-baseline    store result as baseline

Every full run is compared with evaluation/results/baseline.json. The exit
code is 1 when a question that passed in the baseline now fails.
"""
import argparse
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from openai.resources.responses import Responses

from agents.graph import build_graph
from db.database import SessionLocal
from db.repositories.filing_chunk_repository import FilingChunkRepository
from embeddings.embedder import Embedder
from evaluation.graders import (
    declined_to_answer,
    first_evidence_rank,
    missing_facts,
)
from generation.answer_generator import AnswerGenerator
from generation.comparison_generator import ComparisonGenerator
from retrieval.reranker import get_reranker
from retrieval.vector_retriever import VectorRetriever
from services.answer_service import AnswerService
from services.comparison_service import ComparisonService

EVAL_DIR = Path(__file__).resolve().parent
GOLDEN_SET = EVAL_DIR / "golden_set.json"
RESULTS_DIR = EVAL_DIR / "results"
BASELINE = RESULTS_DIR / "baseline.json"

# How deep to look for the evidence when diagnosing a retrieval miss.
CANDIDATE_DEPTH = 50


class Recorder:
    """Wraps a service method so the graph runs unchanged while we keep
    the full result, including the source chunks the API does not return."""

    def __init__(self, service, method: str):
        self.result = None
        original = getattr(service, method)

        def recorded(**kwargs):
            self.result = original(**kwargs)
            return self.result

        setattr(self, method, recorded)


class TokenCounter:
    """Counts tokens of every OpenAI Responses call made by the app."""

    def __init__(self):
        self.total = 0
        for name in ("create", "parse"):
            setattr(Responses, name, self._counted(getattr(Responses, name)))

    def _counted(self, original):
        def call(*args, **kwargs):
            response = original(*args, **kwargs)
            if response.usage:
                self.total += response.usage.total_tokens
            return response
        return call


def evidence_targets(case: dict) -> list[tuple[str, list[str]]]:
    """(filing_date, evidence) pairs the question depends on."""
    targets = []
    if case["evidence"]:
        targets.append((case["filing_date"], case["evidence"]))
    if case.get("previous_evidence"):
        targets.append(
            (case["previous_filing_date"], case["previous_evidence"])
        )
    return targets


def check_golden_set(cases: list[dict], repository) -> list[str]:
    """Problems that would make scores meaningless, e.g. a missing filing."""
    problems = []
    filings = {}

    def texts(case, filing_date):
        key = (case["ticker"], case["form_type"], filing_date)
        if key not in filings:
            filings[key] = [c.text for c in repository.get_chunks(*key)]
            if not filings[key]:
                problems.append(f"filing not ingested: {' '.join(key)}")
        return filings[key]

    for case in cases:
        texts(case, case["filing_date"])
        for filing_date, evidence in evidence_targets(case):
            stored = texts(case, filing_date)
            if stored and first_evidence_rank(stored, evidence) is None:
                problems.append(
                    f"{case['id']}: evidence not in the {filing_date} filing"
                )
    return problems


def search_ranks(case: dict, retriever) -> list[int | None]:
    """Rank of the evidence in each filing, searching deeper than the app."""
    ranks = []
    for filing_date, evidence in evidence_targets(case):
        chunks = retriever.retrieve(
            query=case["question"],
            ticker=case["ticker"],
            form_type=case["form_type"],
            filing_date=filing_date,
            section=case.get("section"),
            top_k=CANDIDATE_DEPTH,
        )
        ranks.append(first_evidence_rank([c.text for c in chunks], evidence))
    return ranks


def run_case(case, answer_service, comparison_service, tokens) -> dict:
    answers = Recorder(answer_service, "answer")
    comparisons = Recorder(comparison_service, "compare")
    graph = build_graph(
        answer_service=answers, comparison_service=comparisons
    )

    tokens_before = tokens.total
    started = time.perf_counter()
    state = graph.invoke({
        "ticker": case["ticker"],
        "form_type": case["form_type"],
        "filing_date": case["filing_date"],
        "comparison_filing_date": case.get("comparison_filing_date"),
        "section": case.get("section"),
        "query": case["question"],
        "route": None,
        "answer": None,
    })
    seconds = time.perf_counter() - started

    if comparisons.result:
        sources = (
            comparisons.result.current_sources
            + comparisons.result.previous_sources
        )
    else:
        sources = answers.result.sources

    expected_route = (
        "COMPARISON" if case["type"] == "comparison" else "ANSWER"
    )
    missing = missing_facts(state["answer"], case["expected"])
    if case["type"] == "unanswerable":
        answer_ok = declined_to_answer(state["answer"])
    else:
        answer_ok = not missing

    # Every filing the question depends on must contribute its evidence.
    retrieval_ok = all(
        first_evidence_rank(
            [c.text for c in sources if str(c.filing_date) == filing_date],
            evidence,
        )
        for filing_date, evidence in evidence_targets(case)
    )

    return {
        "route_ok": state["route"] == expected_route,
        "retrieval_ok": retrieval_ok,
        "answer_ok": answer_ok,
        "missing": missing,
        "answer": state["answer"],
        "sources": [
            f"{c.filing_date} {c.section} #{c.chunk_index}" for c in sources
        ],
        "tokens": tokens.total - tokens_before,
        "seconds": round(seconds, 2),
    }


def summarize(results: list[dict]) -> dict:
    def score(key, rows):
        return f"{sum(bool(r.get(key)) for r in rows)}/{len(rows)}"

    with_evidence = [r for r in results if r["type"] != "unanswerable"]
    # A supplied comparison date or section bypasses the LLM router / search.
    routed = [r for r in results if r["router_used"]]
    ranks = [rank for r in results for rank in r["search_ranks"]]
    summary = {
        "search_mrr": round(
            sum(1 / rank for rank in ranks if rank) / len(ranks), 3
        ) if ranks else None,
        f"search_found_in_top_{CANDIDATE_DEPTH}":
            f"{sum(rank is not None for rank in ranks)}/{len(ranks)}",
        "search_found_in_top_8":
            f"{sum(bool(rank and rank <= 8) for rank in ranks)}/{len(ranks)}",
    }
    if any("answer_ok" in r for r in results):
        timed = [r["seconds"] for r in results if "seconds" in r]
        summary |= {
            "router": score("route_ok", routed),
            "retrieval": score("retrieval_ok", with_evidence),
            "answers": score("answer_ok", results),
            "avg_tokens": round(
                statistics.mean(r.get("tokens", 0) for r in results)
            ),
            "median_seconds": statistics.median(timed),
        }
        for kind in ("answer", "comparison", "unanswerable"):
            rows = [r for r in results if r["type"] == kind]
            if rows:
                summary[f"answers_{kind}"] = score("answer_ok", rows)
    return summary


def print_case(result: dict) -> None:
    def mark(key):
        return "-" if key not in result else "ok" if result[key] else "FAIL"

    print(
        f"{result['id']:22} route={mark('route_ok'):4} "
        f"retrieval={mark('retrieval_ok'):4} answer={mark('answer_ok'):4} "
        f"rank={result['search_ranks']}",
        flush=True,
    )
    if result.get("error"):
        print(f"    error: {result['error']}")
    elif result.get("answer_ok") is False:
        print(f"    missing: {result['missing']}")
        print(f"    answer: {' '.join(result['answer'].split())[:300]}")


def compare_with_baseline(report: dict) -> list[str]:
    """Print score changes; return ids that passed before and fail now."""
    if not BASELINE.exists():
        print("\nNo baseline yet. Store one with --save-baseline.")
        return []

    baseline = json.loads(BASELINE.read_text())
    before = {r["id"]: r for r in baseline["results"]}
    after = {r["id"]: r for r in report["results"]}

    # Totals are only comparable when both runs used the same questions.
    if before.keys() == after.keys():
        print(f"\nCompared with baseline from {baseline['created_at']}:")
        for key, value in report["summary"].items():
            old = baseline["summary"].get(key)
            print(f"  {key:26} {old} -> {value}")

    shared = [i for i in after if i in before]
    regressed = [
        i for i in shared
        if before[i].get("answer_ok") and not after[i].get("answer_ok")
    ]
    fixed = [
        i for i in shared
        if after[i].get("answer_ok") and not before[i].get("answer_ok")
    ]
    print(f"  newly passing: {fixed or 'none'}")
    print(f"  newly failing: {regressed or 'none'}")
    return regressed


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--only", help="run only ids containing this text")
    parser.add_argument("--retrieval-only", action="store_true")
    parser.add_argument("--no-reranker", action="store_true")
    parser.add_argument("--save-baseline", action="store_true")
    args = parser.parse_args()

    if args.save_baseline and (args.only or args.retrieval_only):
        parser.error("a baseline needs a full run")

    cases = json.loads(GOLDEN_SET.read_text())
    if args.only:
        cases = [c for c in cases if args.only in c["id"]]
    if not cases:
        parser.error("no matching questions")

    session = SessionLocal()
    try:
        repository = FilingChunkRepository(session)
        problems = check_golden_set(cases, repository)
        if problems:
            print("Cannot score, fix these first:")
            print("\n".join(f"  - {p}" for p in problems))
            return 2

        retriever = VectorRetriever(
            session=session,
            embedder=Embedder(),
            reranker=None if args.no_reranker else get_reranker(),
        )
        answer_service = AnswerService(
            retriever=retriever, answer_generator=AnswerGenerator()
        )
        comparison_service = ComparisonService(
            repository=repository,
            comparison_generator=ComparisonGenerator(),
            retriever=retriever,
        )
        tokens = TokenCounter()

        results = []
        for case in cases:
            result = {
                "id": case["id"],
                "type": case["type"],
                "question": case["question"],
                "router_used": not case.get("comparison_filing_date"),
                "search_ranks": search_ranks(case, retriever),
            }
            if not args.retrieval_only:
                try:
                    result |= run_case(
                        case, answer_service, comparison_service, tokens
                    )
                except Exception as exc:  # one failure must not end the run
                    result |= {
                        "route_ok": False,
                        "retrieval_ok": False,
                        "answer_ok": False,
                        "error": f"{type(exc).__name__}: "
                                 f"{getattr(exc, 'detail', exc)}",
                    }
            print_case(result)
            results.append(result)
    finally:
        session.close()

    report = {
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "summary": summarize(results),
        "results": results,
    }
    print("\nSUMMARY")
    for key, value in report["summary"].items():
        print(f"  {key:26} {value}")

    if args.retrieval_only:
        return 0

    RESULTS_DIR.mkdir(exist_ok=True)
    payload = json.dumps(report, indent=2, ensure_ascii=False)
    (RESULTS_DIR / "latest.json").write_text(payload)

    if args.save_baseline:
        BASELINE.write_text(payload)
        print(f"\nSaved baseline: {BASELINE}")
        return 0

    return 1 if compare_with_baseline(report) else 0


if __name__ == "__main__":
    sys.exit(main())
