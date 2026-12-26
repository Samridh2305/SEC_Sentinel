"""Claude picks the figures and calculations; code verifies and computes."""
import re
from typing import Literal

from pydantic import BaseModel

from analysis.calculator import (
    CalculationError,
    Operation,
    Quantity,
    calculate,
    parse_printed,
)
from common.logger import logger
from db.models.filing_chunk import FilingChunk
from generation.citations import format_sources, resolve_citations
from generation.llm import APP_MODEL, build_chat_model, generate_structured
from models.answer import Answer
from prompts.quant_prompt import QUANT_PROMPT, QUANT_SYSTEM_PROMPT


class Figure(BaseModel):
    id: str
    name: str
    period: str
    source: int
    quote: str
    printed: str
    unit: Literal["USD", "shares", "percent", "count"]
    scale: Literal["ones", "thousands", "millions", "billions"]


class Calculation(BaseModel):
    id: str
    label: str
    operation: Operation
    operands: list[str]
    years: int | None


class CalculationPlan(BaseModel):
    figures: list[Figure]
    calculations: list[Calculation]
    missing: str | None


class QuantGenerator:

    def __init__(self, model: str = APP_MODEL):
        self.llm = build_chat_model(model)

    def generate(self, query: str, chunks: list[FilingChunk]) -> Answer | None:
        """None when nothing could be calculated from verified figures."""
        plan = generate_structured(
            self.llm,
            CalculationPlan,
            QUANT_SYSTEM_PROMPT,
            QUANT_PROMPT.format(
                sources=format_sources(chunks, label_filing=True), query=query
            ),
        )
        lines = run_plan(plan, chunks)
        if not lines:
            return None
        if plan.missing:
            lines.append(f"\nNot calculated: {plan.missing}")

        text, citations = resolve_citations("\n".join(lines), chunks)
        return Answer(text=text, sources=chunks, citations=citations)


def run_plan(plan: CalculationPlan, chunks: list[FilingChunk]) -> list[str]:
    """One line per calculation whose figures are all in the sources."""
    # id -> the quantity, and how a formula shows it
    known: dict[str, tuple[Quantity, str]] = {}

    for figure in plan.figures:
        try:
            quantity = _verified(figure, chunks)
        except CalculationError as exc:
            logger.warning("Figure %s dropped: %s", figure.id, exc)
            continue
        known[figure.id] = (
            quantity,
            f"{figure.name} ({figure.period}) {quantity} [{figure.source}]",
        )

    lines = []
    for step in plan.calculations:
        try:
            operands = [known[operand] for operand in step.operands]
            result = calculate(
                step.operation, [quantity for quantity, _ in operands],
                step.years,
            )
        except KeyError as exc:
            logger.warning("Calculation %s dropped: no %s", step.id, exc)
            continue
        except CalculationError as exc:
            logger.warning("Calculation %s dropped: %s", step.id, exc)
            continue
        known[step.id] = (result, f"{step.label} {result}")
        formula = _formula(step, [shown for _, shown in operands])
        lines.append(
            f"- **{step.label}: {_result(step.operation, result)}** "
            f"= {formula}"
        )
    return lines


def _verified(figure: Figure, chunks: list[FilingChunk]) -> Quantity:
    if not 1 <= figure.source <= len(chunks):
        raise CalculationError(f"there is no source {figure.source}")

    quote = _squash(figure.quote)
    if not quote or quote not in _squash(chunks[figure.source - 1].text):
        raise CalculationError("the quote is not in the source")

    # A whole number: "8,834" must not match inside "478,834".
    printed = figure.printed.strip()
    if not printed or not re.search(
        rf"(?<![\d.,]){re.escape(printed)}(?!\d|[.,]\d)", quote
    ):
        raise CalculationError(f"{printed!r} is not in the quote")
    # Copied without its brackets, a loss would turn into a profit.
    if not printed.startswith(("(", "$(")) and re.search(
        rf"\(\$?{re.escape(printed)}\)", quote
    ):
        printed = f"({printed})"
    return parse_printed(printed, figure.unit, figure.scale)


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _result(operation: str, result: Quantity) -> str:
    if operation not in ("change", "percent_change", "cagr"):
        return str(result)
    size = str(Quantity(
        abs(result.value), result.unit, result.scale, result.decimals
    ))
    if result.value == 0:
        return "unchanged"
    suffix = " a year" if operation == "cagr" else ""
    return f"{'up' if result.value > 0 else 'down'} {size}{suffix}"


def _formula(step: Calculation, shown: list[str]) -> str:
    if step.operation in ("percent_change", "cagr"):
        over = f" over {step.years} years" if step.operation == "cagr" else ""
        return f"from {shown[1]} to {shown[0]}{over}"
    if step.operation == "average":
        return f"({' + '.join(shown)}) ÷ {len(shown)}"
    sign = {"change": " − ", "sum": " + "}.get(step.operation, " ÷ ")
    return sign.join(shown)
