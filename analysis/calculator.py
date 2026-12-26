"""Exact arithmetic on figures copied from a filing. No model involved."""
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal

Unit = Literal["USD", "shares", "percent", "count", "points", "times"]
Operation = Literal[
    "change", "percent_change", "percent_of", "ratio", "sum", "average", "cagr"
]

SCALES = {
    "ones": Decimal(1),
    "thousands": Decimal(10) ** 3,
    "millions": Decimal(10) ** 6,
    "billions": Decimal(10) ** 9,
}


class CalculationError(ValueError):
    """The calculation is impossible or would be misleading."""


@dataclass(frozen=True)
class Quantity:
    # In single dollars, shares and so on, so scales can be mixed safely.
    value: Decimal
    unit: Unit
    # How to show it: the filing's scale and number of decimals.
    scale: str = "ones"
    decimals: int = 0

    def __str__(self) -> str:
        shown = self.value / SCALES[self.scale]
        number = f"{abs(shown):,.{self.decimals}f}"
        sign = "-" if shown < 0 and number.strip("0.,") else ""
        if self.unit == "percent":
            return f"{sign}{number}%"
        if self.unit == "points":
            return f"{sign}{number} percentage points"
        if self.unit == "times":
            return f"{sign}{number} times"
        word = "" if self.scale == "ones" else f" {self.scale[:-1]}"
        if self.unit == "USD":
            return f"{sign}${number}{word}"
        return f"{sign}{number}{word}" + (
            " shares" if self.unit == "shares" else ""
        )


def parse_printed(printed: str, unit: Unit, scale: str) -> Quantity:
    """Reads a number as filings print it: "$1,234", "(321)" or "27.1%"."""
    text = printed.strip()
    negative = text.startswith(("(", "-", "−", "$(", "$-"))
    digits = re.sub(r"[$,%()\s−-]", "", text)
    try:
        number = Decimal(digits)
    except InvalidOperation:
        raise CalculationError(f"{printed!r} is not a number") from None
    if not number.is_finite():
        raise CalculationError(f"{printed!r} is not a number")
    if unit == "percent":
        scale = "ones"
    return Quantity(
        value=(-number if negative else number) * SCALES[scale],
        unit=unit,
        scale=scale,
        decimals=len(digits.partition(".")[2]),
    )


def calculate(
    operation: Operation, operands: list[Quantity], years: int | None = None
) -> Quantity:
    """The newer figure, or the numerator, is always the first operand."""
    if operation in ("sum", "average"):
        if len(operands) < 2:
            raise CalculationError(f"{operation} needs at least two figures")
    elif len(operands) != 2:
        raise CalculationError(f"{operation} needs exactly two figures")

    first, *others = operands
    same_unit = all(other.unit == first.unit for other in others)
    values = [operand.value for operand in operands]
    decimals = max(operand.decimals for operand in operands)

    if operation == "ratio":
        if values[1] == 0:
            raise CalculationError("cannot divide by zero")
        if same_unit:
            return Quantity(values[0] / values[1], "times", decimals=2)
        if first.unit == "USD" and others[0].unit in ("shares", "count"):
            return Quantity(values[0] / values[1], "USD", decimals=2)
        raise CalculationError("the figures have different units")

    if not same_unit:
        raise CalculationError("the figures have different units")

    if operation == "change":
        unit = "points" if first.unit == "percent" else first.unit
        return Quantity(values[0] - values[1], unit, first.scale, decimals)
    if operation == "sum":
        return Quantity(sum(values), first.unit, first.scale, decimals)
    if operation == "average":
        return Quantity(
            sum(values) / len(values), first.unit, first.scale,
            max(decimals, 1),
        )

    if operation == "percent_of":
        if values[1] == 0:
            raise CalculationError("cannot divide by zero")
        return Quantity(values[0] / values[1] * 100, "percent", decimals=1)

    # Growth from zero or from a loss has no meaningful percentage.
    if values[1] <= 0:
        raise CalculationError("growth from zero or a loss is not meaningful")
    if first.unit == "percent":
        raise CalculationError("use change for percentages")

    if operation == "percent_change":
        growth = values[0] / values[1] - 1
    else:
        if not years or years < 1:
            raise CalculationError("cagr needs the number of years")
        if values[0] <= 0:
            raise CalculationError("cagr needs positive figures")
        growth = (values[0] / values[1]) ** (Decimal(1) / years) - 1
    return Quantity(growth * 100, "percent", decimals=1)
