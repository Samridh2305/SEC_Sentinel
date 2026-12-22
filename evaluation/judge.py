"""LLM judge: is every claim in an answer supported by its source chunks?"""
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from langchain_core.callbacks import get_usage_metadata_callback
from pydantic import BaseModel

from generation.llm import build_chat_model, generate_structured

# Stronger than the model that writes the answers. Check a new choice with
# check_judge.py first: weaker judges accepted false claims there.
JUDGE_MODEL = "claude-opus-5-5"
WORKERS = 8

INSTRUCTIONS = """
You check whether answers about SEC filings are supported by their sources.

You receive SOURCES (excerpts from one or two filings), a QUESTION and an
ANSWER. Split the ANSWER into single facts and judge each one using only the
SOURCES, never your own knowledge. Be skeptical: look for the mistake.

Splitting:
- One fact per claim. A sentence with three numbers is at least three claims,
  and "A, B and C are unchanged" is three claims.
- Make each claim readable on its own: name the filing, period and unit.
- Keep the wording and the numbers of the ANSWER, including its mistakes.
- Judge a cause ("because", "due to") as its own claim.
- Cover the whole ANSWER. Skip only headings, repetitions, and sentences that
  introduce or restate the question.

For each claim, first fill in "evidence": copy the exact source text that
decides it, with the filing it comes from. A claim that compares filings, or
says something is new, removed, changed or unchanged, needs evidence from
EACH filing. If a filing has no such text, use an empty quote for it.
Then use "reasoning" to compare the claim with those quotes: same filing,
period, number, unit and direction? Redo any arithmetic.

Then choose the verdict:
- "supported": the quotes state it, or it follows from them by simple
  arithmetic, rounding or rewording.
- "contradicted": the sources say something different, such as another
  number, unit, period, direction or filing.
- "not_found": the sources neither state nor contradict it. Plausible
  causes, significance or background that the sources do not give are
  "not_found". So is a claim that a filing reports something which is only
  in the other filing.

Details:
- Table columns run from the newest period to the oldest unless labelled.
  Check which periods each filing really covers.
- Financial tables are in millions unless stated otherwise.
- A claim that the excerpts do not contain something is "supported" if the
  SOURCES indeed do not contain it.
- A plain summary of facts that are supported is itself "supported".
- Mild wording such as "strong", "significant" or "notable" is not a mistake
  when the numbers fit it. Judge the facts in the sentence, not the adjective.
"""


class Evidence(BaseModel):
    filing: str
    quote: str


class Claim(BaseModel):
    claim: str
    evidence: list[Evidence]
    reasoning: str
    verdict: Literal["supported", "contradicted", "not_found"]


class Judgement(BaseModel):
    claims: list[Claim]


def format_sources(chunks) -> str:
    """Group chunks by filing so the judge can tell the periods apart."""
    filings = {}
    for chunk in chunks:
        key = f"{chunk.ticker} {chunk.form_type} filed {chunk.filing_date}"
        filings.setdefault(key, []).append(
            f"[{chunk.section}, chunk {chunk.chunk_index}]\n{chunk.text}"
        )
    return "\n\n".join(
        f"=== {filing} ===\n\n" + "\n\n".join(texts)
        for filing, texts in filings.items()
    )


def total_tokens(usage) -> int:
    return sum(u["total_tokens"] for u in usage.usage_metadata.values())


def describe_error(exc: Exception) -> str:
    """The app hides causes from its users; an eval report should show them."""
    cause = exc.__cause__ or exc
    return f"{type(cause).__name__}: {getattr(cause, 'detail', cause)}"


class FaithfulnessJudge:

    def __init__(self, model: str = JUDGE_MODEL):
        # Long answers have dozens of claims, so allow a long, streamed reply.
        # A refusal counts as a failed call instead of falling back to
        # another model, which would mix two judges in one score.
        self.llm = build_chat_model(
            model,
            effort="high",
            max_tokens=32000,
            max_retries=5,
            streaming=True,
        )

    def judge(self, question: str, answer: str, sources: str) -> dict:
        with get_usage_metadata_callback() as usage:
            claims = generate_structured(
                self.llm,
                Judgement,
                INSTRUCTIONS,
                f"SOURCES:\n\n{sources}\n\n"
                f"QUESTION:\n{question}\n\nANSWER:\n{answer}",
            ).claims
        return {
            "claims": len(claims),
            "unsupported": [
                c.model_dump() for c in claims if c.verdict != "supported"
            ],
            # Kept so a person can audit what the judge accepted.
            "supported": [
                c.claim for c in claims if c.verdict == "supported"
            ],
            "tokens": total_tokens(usage),
        }

    def judge_all(self, jobs: list[tuple]) -> list[dict]:
        """Judge (question, answer, sources) jobs in parallel, in order.

        A failed call gives {"error": ...} so one failure cannot end a run.
        """
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            return list(pool.map(self._judge_safely, jobs))

    def _judge_safely(self, job: tuple) -> dict:
        try:
            return self.judge(*job)
        except Exception as exc:
            return {"error": describe_error(exc)}
