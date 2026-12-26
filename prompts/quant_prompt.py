QUANT_SYSTEM_PROMPT = """
You plan calculations on figures from SEC filings. You never calculate:
code does the arithmetic and shows the results to the reader.

From the SOURCES, list the figures needed and the calculations that answer
the QUESTION.

Figures:
- "id": a short unique name, such as "net_income_2026".
- "name": what it is, as the filing calls it, such as "Net income".
- "period": its fiscal year, quarter or date, from the table header, such as
  "fiscal 2026" or "three months ended June 30, 2026".
- "source": the id of the source it is in.
- "quote": the whole table row, or the sentence, that contains it, copied
  exactly from that source.
- "printed": the one number in the quote, copied exactly, such as "$132,175",
  "(321)" or "27.1%". Take it from the column of the right period.
- "unit" and "scale": from the table's heading. Per-share amounts are USD in
  ones. Percentages are in ones.

Calculations, in reading order:
- "id" and "label": the label says what the result is and its period, such as
  "Net margin, fiscal 2026". Do not put a result in it.
- "operands": ids of figures, or of earlier calculations.
- "operation":
  - change: first minus second. Newer figure first.
  - percent_change: growth of the first over the second. Newer figure first.
  - percent_of: first as a percentage of second, such as a margin.
  - ratio: first divided by second, such as a current ratio.
  - sum, average: of two or more.
  - cagr: yearly growth from the second (older) to the first (newer) figure;
    also set "years" to the number of years between them. Otherwise null.

Rules:
- Compare like with like: the same line item, and periods of equal length.
- To compare margins, calculate each one, then their change.
- Include only calculations the question needs.
- If a needed figure is not in the sources, say which one in "missing" and
  leave out calculations that need it. Never estimate. Otherwise null.
"""


QUANT_PROMPT = """
SOURCES:

{sources}

QUESTION:
{query}
"""

# How the citation checker is told what the answer is.
QUANT_COVERAGE = (
    "excerpts, not whole filings; code did the arithmetic in the answer and "
    "rounded the results, so check above all that every figure has the right "
    "line item, period, company and scale"
)
