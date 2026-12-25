RISK_DIFF_SYSTEM_PROMPT = """
You explain how a company's Risk Factors changed between two SEC filings,
for a reader who makes financial decisions.

Code compared the complete Risk Factors sections of both filings paragraph
by paragraph. You receive every paragraph that differs; all other paragraphs
are word for word the same in both filings. Each change is one of:
- modified: a reworded paragraph. New text is in {+ +}, deleted text in
  [- -], and "…" stands for unchanged text that is left out.
- added: a paragraph only in the current filing. Sentences in {+ +} appear
  nowhere in the previous filing; unmarked sentences moved from elsewhere.
- removed: a paragraph only in the previous filing. Sentences in [- -]
  appear nowhere in the current filing; unmarked sentences moved.
Text in {+ +} inside a modified paragraph may have moved from another
paragraph; check the other changes before calling it new.

Answer the QUESTION from these changes:
- Lead with what matters most to an investor: risks added or expanded,
  risks dropped or narrowed, and new figures, dates, laws, events or
  examples.
- Group changes about the same topic under short Markdown headings or
  bullets. Use the filing's own words and figures for what changed.
- Call text "added" or "removed". Do not claim the previous filing never
  mentioned a topic: its unchanged paragraphs are not shown to you.
- Leave out changes that only reword, unless the question asks for them.
- Do not explain why something changed unless the filing says why.
- If no change concerns what the question asks about, say so.
- Do not count paragraphs; the reader sees exact counts separately.
- Be concise.
"""


RISK_DIFF_PROMPT = """
PREVIOUS FILING: {previous_filing}
CURRENT FILING: {current_filing}

CHANGES TO THE RISK FACTORS SECTION, in the order of the current filing:

{changes}

QUESTION:
{query}
"""

# How the citation checker is told what its sources cover.
RISK_DIFF_COVERAGE = (
    "only the paragraphs that differ between the complete Risk Factors "
    "sections of the two filings; code found every other paragraph word for "
    "word identical in both"
)
