"""Run the golden questions through the real agent graph and score each stage.

    python -m evaluation.run_eval                    full run (paid LLM calls)
    python -m evaluation.run_eval --retrieval-only   search only, free
    python -m evaluation.run_eval --only meta        ids containing "meta"
    python -m evaluation.run_eval --no-reranker      switch the reranker off
    python -m evaluation.run_eval --no-checker       skip the citation checker
    python -m evaluation.run_eval --no-judge         skip the claim check
    python -m evaluation.run_eval --judge-model claude-sonnet-5-5
                                                     cheaper judge, for dev
    python -m evaluation.run_eval --save-baseline    store result as baseline

To save credits while iterating, combine --only with --no-judge or a cheaper
--judge-model. A baseline always uses the default judge.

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

from langchain_core.callbacks import get_usage_metadata_callback

from agents.citation_checker import CitationChecker
from agents.graph import build_graph
from db.database import SessionLocal
from db.repositories.filing_chunk_repository import FilingChunkRepository
from embeddings.embedder import Embedder
from evaluation.graders import (
    declined_to_answer,
    first_evidence_rank,
    missing_facts,
)
from evaluation.judge import (
    JUDGE_MODEL,
    FaithfulnessJudge,
    describe_error,
    format_sources,
    total_tokens,
)
from generation.answer_generator import AnswerGenerator
from generation.citations import strip_citations
from generation.comparison_generator import ComparisonGenerator
from generation.risk_diff_generator import RiskDiffGenerator
from retrieval.reranker import get_reranker
from retrieval.vector_retriever import VectorRetriever
from services.answer_service import AnswerService
from services.comparison_service import ComparisonService
from services.risk_diff_service import RiskDiffService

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


def run_case(case, answer_service, comparison_service, risk_diff_service, checker) -> tuple[dict, list]:
    """Returns the graded result and the chunks the answer was based on."""
    answers = Recorder(answer_service, "answer")
    comparisons = Recorder(comparison_service, "compare")
    risk_diffs = Recorder(risk_diff_service, "compare")
    graph = build_graph(
        answer_service=answers, comparison_service=comparisons,
        citation_checker=checker, risk_diff_service=risk_diffs,
    )

    started = time.perf_counter()
    with get_usage_metadata_callback() as usage:
        state = graph.invoke({
            "ticker": case["ticker"],
            "form_type": case["form_type"],
            "filing_date": case["filing_date"],
            "comparison_filing_date": case.get("comparison_filing_date"),
            "section": case.get("section"),
            "query": case["question"],
            "route": None,
            "answer": None,
            "citations": None,
            "sources": None,
            "verification": None,
            "risk_diff": None,
        })
    seconds = time.perf_counter() - started

    if risk_diffs.result:
        sources = risk_diffs.result[0].sources
    elif comparisons.result:
        sources = (
            comparisons.result.current_sources
            + comparisons.result.previous_sources
        )
    else:
        sources = answers.result.sources

    expected_route = {
        "comparison": "COMPARISON", "risk_diff": "RISK_DIFF"
    }.get(case["type"], "ANSWER")
    # Markers such as [2] are not part of the facts.
    answer = strip_citations(state["answer"])
    missing = missing_facts(answer, case["expected"])
    if case["type"] == "unanswerable":
        answer_ok = declined_to_answer(answer)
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
        # Can a reader find every expected fact in the cited passages?
        "citations_ok": not missing_facts(
            "\n".join(c.text for c in state["citations"]), case["expected"]
        ),
        "verification": (
            state["verification"].model_dump()
            if state["verification"] else None
        ),
        "missing": missing,
        "answer": state["answer"],
        "cited": [
            f"[{c.number}] {c.filing_date} {c.section}"
            for c in state["citations"]
        ],
        "sources": [
            f"{c.filing_date} {c.section} #{c.chunk_index}" for c in sources
        ],
        "tokens": total_tokens(usage),
        "seconds": round(seconds, 2),
    }, sources


def add_judgements(
    results: list[dict], sources: dict[str, str], model: str = JUDGE_MODEL
) -> None:
    """Check every claim of every answer against its sources."""
    answered = [r for r in results if r["id"] in sources]
    print(f"\nJudging {len(answered)} answers...", flush=True)
    judgements = FaithfulnessJudge(model).judge_all([
        (r["question"], strip_citations(r["answer"]), sources[r["id"]])
        for r in answered
    ])
    for result, judgement in zip(answered, judgements):
        result["judge"] = judgement
        if "error" in judgement:
            print(f"{result['id']:22} judge failed: {judgement['error']}")
        for claim in judgement.get("unsupported", []):
            print(f"{result['id']:22} {claim['verdict']}: {claim['claim']}")


def failed_calls(results: list[dict]) -> list[str]:
    """Ids whose score reflects an outage rather than the app's quality."""
    return [
        r["id"] for r in results
        if "error" in r or "error" in r.get("judge", {})
    ]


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
            "citations": score("citations_ok", with_evidence),
            "avg_tokens": round(
                statistics.mean(r.get("tokens", 0) for r in results)
            ),
            "median_seconds": statistics.median(timed) if timed else None,
        }
        checks = [r["verification"] for r in results if r.get("verification")]
        if checks:
            summary["checker_corrected_answers"] = (
                f"{sum(c['status'] == 'corrected' for c in checks)}"
                f"/{len(checks)}"
            )
            summary["checker_failures"] = sum(
                c["status"] == "unchecked" for c in checks
            )
        for kind in ("answer", "comparison", "risk_diff", "unanswerable"):
            rows = [r for r in results if r["type"] == kind]
            if rows:
                summary[f"answers_{kind}"] = score("answer_ok", rows)

    judged = [r["judge"] for r in results if "claims" in r.get("judge", {})]
    if judged:
        claims = sum(j["claims"] for j in judged)
        unsupported = sum(len(j["unsupported"]) for j in judged)
        summary |= {
            "faithfulness":
                f"{(claims - unsupported) / max(claims, 1):.1%}",
            "claims_supported": f"{claims - unsupported}/{claims}",
            "fully_supported_answers":
                f"{sum(not j['unsupported'] for j in judged)}/{len(judged)}",
            "judge_failures": sum("error" in r.get("judge", {}) for r in results),
            "judge_tokens": sum(j["tokens"] for j in judged),
        }
    return summary


def print_case(result: dict) -> None:
    def mark(key):
        return "-" if key not in result else "ok" if result[key] else "FAIL"

    print(
        f"{result['id']:22} route={mark('route_ok'):4} "
        f"retrieval={mark('retrieval_ok'):4} answer={mark('answer_ok'):4} "
        f"cited={mark('citations_ok'):4} "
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
    parser.add_argument("--no-checker", action="store_true")
    parser.add_argument("--no-judge", action="store_true")
    parser.add_argument("--judge-model", default=JUDGE_MODEL)
    parser.add_argument("--save-baseline", action="store_true")
    args = parser.parse_args()

    if args.save_baseline and (
        args.only or args.retrieval_only or args.no_judge
        or args.judge_model != JUDGE_MODEL
    ):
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

        risk_diff_service = RiskDiffService(
            repository=repository, generator=RiskDiffGenerator()
        )
        checker = None if args.no_checker else CitationChecker()

        results = []
        judge_sources = {}
        for case in cases:
            result = {
                "id": case["id"],
                "type": case["type"],
                "question": case["question"],
                "router_used": not (
                    case.get("comparison_filing_date") and case.get("section")
                ),
                "search_ranks": search_ranks(case, retriever),
            }
            if not args.retrieval_only:
                try:
                    graded, sources = run_case(
                        case, answer_service, comparison_service,
                        risk_diff_service, checker,
                    )
                    result |= graded
                    judge_sources[case["id"]] = format_sources(sources)
                except Exception as exc:  # one failure must not end the run
                    result |= {
                        "route_ok": False,
                        "retrieval_ok": False,
                        "answer_ok": False,
                        "error": describe_error(exc),
                    }
            print_case(result)
            results.append(result)

        # Afterwards, so judging does not affect the app's measured speed.
        if judge_sources and not args.no_judge:
            add_judgements(results, judge_sources, args.judge_model)
    finally:
        session.close()

    report = {
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        # Scores from different judges are not comparable.
        "judge_model": None if args.no_judge else args.judge_model,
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
        failed = failed_calls(results)
        if failed:
            print(f"\nBaseline not saved, calls failed for: {failed}")
            return 2
        BASELINE.write_text(payload)
        print(f"\nSaved baseline: {BASELINE}")
        return 0

    return 1 if compare_with_baseline(report) else 0


if __name__ == "__main__":
    sys.exit(main())
