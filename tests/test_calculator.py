import pytest

from analysis.calculator import CalculationError, calculate, parse_printed


def usd(printed, scale="millions"):
    return parse_printed(printed, "USD", scale)


@pytest.mark.parametrize("printed, unit, scale, shown", [
    ("$132,175", "USD", "millions", "$132,175 million"),
    ("(321)", "USD", "millions", "-$321 million"),
    ("$(1,139)", "USD", "millions", "-$1,139 million"),
    ("$8.98", "USD", "ones", "$8.98"),
    ("27.1%", "percent", "millions", "27.1%"),
    ("14,720,306", "shares", "thousands", "14,720,306 thousand shares"),
    ("167,000", "count", "ones", "167,000"),
])
def test_reads_numbers_as_filings_print_them(printed, unit, scale, shown):
    assert str(parse_printed(printed, unit, scale)) == shown


@pytest.mark.parametrize("printed", ["—", "", "n/a", "12-34x", "NaN"])
def test_rejects_text_that_is_not_a_number(printed):
    with pytest.raises(CalculationError):
        usd(printed)


@pytest.mark.parametrize("operation, first, second, shown", [
    ("change", usd("478,834"), usd("416,161"), "$62,673 million"),
    ("change", usd("(321)"), usd("269"), "-$590 million"),
    ("percent_change", usd("158,063"), usd("133,050"), "18.8%"),
    ("percent_of", usd("132,175"), usd("478,834"), "27.6%"),
    ("ratio", usd("173,857"), usd("169,915"), "1.02 times"),
    ("sum", usd("82,252"), usd("66,124"), "$148,376 million"),
    ("average", usd("100"), usd("101"), "$100.5 million"),
])
def test_operations(operation, first, second, shown):
    assert str(calculate(operation, [first, second])) == shown


def test_mixed_scales_are_converted():
    result = calculate("percent_of", [usd("500"), usd("2", "billions")])
    assert str(result) == "25.0%"


def test_yearly_growth():
    result = calculate("cagr", [usd("121"), usd("100")], years=2)
    assert str(result) == "10.0%"


def test_dollars_per_share():
    shares = parse_printed("14,720,306", "shares", "thousands")
    assert str(calculate("ratio", [usd("132,175"), shares])) == "$8.98"


def test_margins_change_by_percentage_points_without_rounding_first():
    new = calculate("percent_of", [usd("155,237"), usd("331,839")])
    old = calculate("percent_of", [usd("128,528"), usd("281,724")])
    assert str(calculate("change", [new, old])) == "1.2 percentage points"


@pytest.mark.parametrize("operation, first, second, years", [
    ("percent_of", usd("5"), usd("0"), None),
    ("ratio", usd("5"), usd("0"), None),
    ("percent_change", usd("5"), usd("(3)"), None),
    ("percent_change", usd("5"), usd("0"), None),
    ("cagr", usd("5"), usd("3"), None),
    ("cagr", usd("(5)"), usd("3"), 2),
    ("change", usd("5"), parse_printed("5%", "percent", "ones"), None),
])
def test_refuses_impossible_or_misleading_results(
    operation, first, second, years
):
    with pytest.raises(CalculationError):
        calculate(operation, [first, second], years)
