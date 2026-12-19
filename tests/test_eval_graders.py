import pytest

from evaluation.graders import (
    contains_number,
    declined_to_answer,
    first_evidence_rank,
    missing_facts,
)

NET_INCOME = {"amount": 132175, "unit": "million"}


@pytest.mark.parametrize("answer", [
    "Net income was $132,175 million.",
    "Net income was $132,175.",
    "Net income was $132.175 billion.",
    "Net income was about $132.2 billion.",
    "Net income was $132.2B, up from $112.0B.",
])
def test_accepts_the_same_amount_in_any_format(answer):
    assert contains_number(answer, NET_INCOME)


@pytest.mark.parametrize("answer", [
    "Net income was $112,010 million.",
    "Net income was $132,175 billion.",
    "Net income was $132.3 billion.",
    "Net income was $130 billion.",
    "Net income rose 132.175%.",
    "Net income was $1,132,175 million.",
])
def test_rejects_wrong_amounts(answer):
    assert not contains_number(answer, NET_INCOME)


def test_percent_needs_a_percent_sign():
    assert contains_number("Gross margin was 48.8%.", {"percent": 48.8})
    assert not contains_number("Gross margin was 48.8.", {"percent": 48.8})
    assert not contains_number("Gross margin was 46.9%.", {"percent": 48.8})


def test_small_and_plain_numbers():
    assert contains_number("EPS was $8.98.", {"amount": 8.98})
    assert not contains_number("EPS was $9.01.", {"amount": 8.98})
    assert contains_number("3.6 billion people", {"amount": 3.60, "unit": "billion"})


def test_missing_facts_reports_only_what_is_absent():
    facts = [{"text": ["Cupertino"]}, {"amount": 167000}]
    assert missing_facts("Based in cupertino.", facts) == [{"amount": 167000}]


def test_declined_to_answer():
    assert declined_to_answer("The filing does not disclose unit sales.")
    assert not declined_to_answer("Apple sold 230 million iPhones.")


def test_first_evidence_rank():
    assert first_evidence_rank(["a", "b proof", "proof"], ["proof"]) == 2
    assert first_evidence_rank(["a"], ["proof"]) is None
