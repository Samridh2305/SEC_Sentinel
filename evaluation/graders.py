"""Pure grading functions: no database, no LLM calls."""
import re

_SCALES = {
    "trillion": 1e12, "t": 1e12,
    "billion": 1e9, "bn": 1e9, "b": 1e9,
    "million": 1e6, "mn": 1e6, "m": 1e6,
    "thousand": 1e3, "k": 1e3,
}

_NUMBER = re.compile(
    r"(?<![\d.,])(?P<whole>\d{1,3}(?:,\d{3})+|\d+)(?:\.(?P<decimals>\d+))?"
    r"(?:\s*(?P<unit>trillion|billion|million|thousand|percent|bn|mn|%|[tbmk])"
    r"(?![a-z]))?",
    re.IGNORECASE,
)

_DECLINED = re.compile(
    r"(?:do|does|did|is|are|was|were|can)(?:\s+not|n['’]t)\b"
    r"|\bcannot\b|\bno (?:information|mention|data|details?)\b"
    r"|\bnot (?:enough|available|provided|disclosed|specified)\b",
    re.IGNORECASE,
)


def _rounds_to(value: float, step: float, digits: int, expected: float) -> bool:
    """True if `value`, written in steps of `step`, equals or rounds `expected`.

    "$132.2 billion" matches 132,175 million. Figures with fewer than three
    digits must match exactly, so "$130 billion"-style guesses do not pass.
    """
    error = abs(value - expected)
    if error <= abs(expected) * 1e-9:
        return True
    return digits >= 3 and error <= step / 2 * (1 + 1e-9)


def contains_number(text: str, expected: dict) -> bool:
    """expected: {"amount": 132175, "unit": "million"} or {"percent": 48.8}."""
    wants_percent = "percent" in expected
    target = expected["percent"] if wants_percent else expected["amount"]
    table_scale = _SCALES.get(expected.get("unit", ""), 1)

    for match in _NUMBER.finditer(text):
        unit = (match["unit"] or "").lower()
        decimals = match["decimals"] or ""
        whole = match["whole"].replace(",", "")
        value = float(f"{whole}.{decimals or 0}")
        step = 10 ** -len(decimals)
        digits = len((whole + decimals).lstrip("0"))

        if wants_percent:
            if unit in ("%", "percent") and _rounds_to(value, step, digits, target):
                return True
            continue

        if unit in ("%", "percent"):
            continue

        scale = _SCALES.get(unit, 1)
        if _rounds_to(value * scale, step * scale, digits, target * table_scale):
            return True
        # A bare "132,175" copied from a table stated "in millions".
        if not unit and value == target:
            return True

    return False


def missing_facts(answer: str, expected: list[dict]) -> list[dict]:
    """Expected facts the answer does not state.

    Text facts look like {"text": ["Cupertino"]}; any listed option counts.
    """
    missing = []
    for fact in expected:
        if "text" in fact:
            found = any(t.lower() in answer.lower() for t in fact["text"])
        else:
            found = contains_number(answer, fact)
        if not found:
            missing.append(fact)
    return missing


def declined_to_answer(answer: str) -> bool:
    """True if the answer says the filing does not have the information."""
    return bool(_DECLINED.search(answer))


def first_evidence_rank(texts: list[str], evidence: list[str]) -> int | None:
    """1-based position of the first text containing any evidence string."""
    for rank, text in enumerate(texts, start=1):
        if any(snippet in text for snippet in evidence):
            return rank
    return None
