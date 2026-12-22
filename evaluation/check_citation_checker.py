"""Test the citation checker on answers with known, planted errors.

    python -m evaluation.check_citation_checker
    python -m evaluation.check_citation_checker --model claude-haiku-5-5
    python -m evaluation.check_citation_checker --repeat 3

Run this after changing the checker's prompt or model.
"""
import argparse
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from agents.citation_checker import (
    CHECKER_EFFORT,
    CHECKER_MODEL,
    CitationChecker,
)
from evaluation.check_judge import JUDGE_CASES, load_chunks, mentions
from evaluation.judge import WORKERS
from evaluation.run_eval import GOLDEN_SET


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--model", default=CHECKER_MODEL)
    parser.add_argument("--effort", default=CHECKER_EFFORT)
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()

    golden = {q["id"]: q for q in json.loads(GOLDEN_SET.read_text())}
    cases = json.loads(JUDGE_CASES.read_text())
    chunks = load_chunks(cases, golden)
    cases *= args.repeat
    checker = CitationChecker(args.model, args.effort)

    def check(case):
        question = golden[case["golden_id"]]
        started = time.perf_counter()
        _, _, verification = checker.check(
            query=question["question"], answer=case["answer"], citations=[],
            sources=chunks[case["golden_id"]],
            section=question.get("section"),
        )
        return verification, time.perf_counter() - started

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(check, cases))

    planted = caught = false_alarms = failures = 0
    for case, (verification, _) in zip(cases, results):
        if verification.status == "unchecked":
            failures += 1
            continue
        planted += len(case["errors"])
        for error in case["errors"]:
            if any(
                mentions(error, c.original) for c in verification.corrections
            ):
                caught += 1
            else:
                print(f"MISSED       {case['golden_id']}: {error}")
        for c in verification.corrections:
            if not any(mentions(e, c.original) for e in case["errors"]):
                false_alarms += 1
                print(
                    f"FALSE ALARM  {case['golden_id']}: {c.original}\n"
                    f"             -> {c.replacement}\n"
                    f"             {c.reason}"
                )

    print(
        f"\n{args.model} ({args.effort}): caught {caught}/{planted} planted "
        f"errors, {false_alarms} false alarms, {failures} failed calls, "
        f"median {statistics.median(s for _, s in results):.1f}s"
    )
    return 0 if caught == planted and not (false_alarms or failures) else 1


if __name__ == "__main__":
    sys.exit(main())
