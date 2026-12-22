from types import SimpleNamespace

from evaluation.check_judge import mentions
from evaluation.judge import format_sources
from evaluation.run_eval import failed_calls, summarize


def make_result(id, judge):
    return {
        "id": id, "type": "answer", "router_used": True, "search_ranks": [1],
        "route_ok": True, "retrieval_ok": True, "answer_ok": True,
        "tokens": 10, "seconds": 1.0, "judge": judge,
    }


def make_judgement(supported, unsupported):
    return {
        "claims": supported + unsupported,
        "supported": ["fine"] * supported,
        "unsupported": [{"claim": "wrong"}] * unsupported,
        "tokens": 100,
    }


def test_faithfulness_counts_claims_and_ignores_failed_judgements():
    summary = summarize([
        make_result("a", make_judgement(3, 1)),
        make_result("b", make_judgement(4, 0)),
        make_result("c", {"error": "no credits"}),
    ])
    assert summary["faithfulness"] == "87.5%"
    assert summary["claims_supported"] == "7/8"
    assert summary["fully_supported_answers"] == "1/2"
    assert summary["judge_failures"] == 1


def test_failed_calls_finds_app_and_judge_failures():
    app_failure = {"id": "a", "error": "timeout"}
    judge_failure = make_result("b", {"error": "no credits"})
    assert failed_calls([
        app_failure, judge_failure, make_result("c", make_judgement(1, 0))
    ]) == ["a", "b"]


def test_sources_are_grouped_by_filing():
    def chunk(date, text):
        return SimpleNamespace(
            ticker="AAPL", form_type="10-K", filing_date=date,
            section="Business", chunk_index=1, text=text,
        )

    sources = format_sources([
        chunk("2026-11-03", "new one"),
        chunk("2025-10-31", "old"),
        chunk("2026-11-03", "new two"),
    ])
    assert sources.count("===") == 4
    assert sources.index("new two") < sources.index("filed 2025-10-31")


def test_mentions_accepts_any_listed_text():
    assert mentions("Tax Refund", "a one-time tax refund")
    assert mentions(["77,986", "increased"], "Headcount increased")
    assert not mentions(["77,986", "increased"], "Headcount fell")
