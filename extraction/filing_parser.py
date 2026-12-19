import re
from pathlib import Path

from bs4 import BeautifulSoup, NavigableString, Tag

from common.logger import logger
from exceptions.custom_exceptions import ProcessingException

# Markers inserted into the DOM before extracting text. They survive
# whitespace normalisation and are turned into real separators afterwards.
_PARA = "\x00P\x00"
_ROW = "\x00R\x00"
_CELL = "\x00C\x00"
_SPAN = "\x00S\x00"

BLOCK_TAGS = {
    "p", "div", "section", "article", "header", "footer", "center",
    "blockquote", "pre", "ul", "ol", "li", "dl", "dt", "dd",
    "h1", "h2", "h3", "h4", "h5", "h6", "table", "hr", "title",
}

_HIDDEN_STYLE = re.compile(r"display\s*:\s*none", re.IGNORECASE)
_PAGE_NUMBER = re.compile(r"^(?:page\s+)?[-–]?\s*\d{1,3}\s*[-–]?$", re.IGNORECASE)
_TOC_LINK = re.compile(r"^(?:table\s+of\s+contents|index)$", re.IGNORECASE)
# Running page header/footer, e.g. "Apple Inc. | 2025 Form 10-K | 2"
_RUNNING_HEADER = re.compile(
    r"^.{0,80}\|\s*(?:19|20)\d{2}\s+Form\s+\S+\s*\|\s*\d+$",
    re.IGNORECASE,
)
# Running page header naming the current item without the trailing period,
# e.g. "Item 7" at the top of every MD&A page. Real headings have "Item 7."
_RUNNING_ITEM = re.compile(r"^Item\s+\d+[A-Z]?$", re.IGNORECASE)
_BULLET = re.compile(r"^[•●▪◦·]$|^[•●▪◦·]\s*\|$")


class FilingParser:

    def parse(
        self,
        filing_path: Path
    ) -> BeautifulSoup:

        try:
            html = filing_path.read_text(encoding="utf-8")
        except OSError as exc:
            logger.exception("Could not read filing at %s", filing_path)
            raise ProcessingException("Could not read the filing.") from exc

        soup = BeautifulSoup(html, "html.parser")

        return soup

    def clean(
            self,
            soup: BeautifulSoup
    ) -> BeautifulSoup:

        for tag in soup(
                [
                    "script",
                    "style",
                    "meta",
                    "link",
                    "head",
                    "ix:header",
                ]
        ):
            tag.decompose()

        # Inline XBRL hides machine-readable data in display:none blocks.
        for tag in soup.find_all(style=_HIDDEN_STYLE):
            tag.decompose()

        return soup

    def extract_visible_text(
            self,
            soup: BeautifulSoup
    ) -> str:
        """Return the filing's visible text with real structure.

        - Inline elements (spans, fonts, ix tags) are joined without
          inserting line breaks, so words split across tags stay whole.
        - Each block element becomes its own paragraph, separated by a
          blank line, so text splitters can cut on paragraph boundaries.
        - Table rows become single lines with cells joined by " | ";
          rows of one table sit on adjacent lines.
        - Page numbers, running headers and "Table of Contents" links
          are dropped.
        """
        body = soup.body

        if body is None:
            raise ProcessingException(
                "No <body> found."
            )

        # Collapse source-formatting whitespace inside text nodes first so
        # that only our markers decide where line breaks go.
        for node in list(body.find_all(string=True)):
            if type(node) is NavigableString:
                node.replace_with(re.sub(r"\s+", " ", str(node)))

        for br in body.find_all("br"):
            br.replace_with(" " if br.find_parent(["td", "th"]) else _PARA)

        for tag in body.find_all(True):
            if not isinstance(tag, Tag):
                continue

            if tag.name in ("td", "th"):
                # A cell spanning n columns is followed by n-1 placeholder
                # cells so every row keeps the same column positions.
                try:
                    span = max(1, int(tag.get("colspan", 1)))
                except ValueError:
                    span = 1
                tag.insert_after(_CELL + (_SPAN + _CELL) * (span - 1))
            elif tag.name == "tr":
                tag.insert_before(_ROW)
                tag.insert_after(_ROW)
            elif (
                tag.name in BLOCK_TAGS
                and tag.find_parent(["td", "th"]) is None
            ):
                tag.insert_before(_PARA)
                tag.insert_after(_PARA)

        raw = body.get_text(separator="")
        raw = re.sub(r"\s+", " ", raw)

        out: list[str] = []
        pending_bullet = ""
        for block in raw.split(_PARA):
            rows = block.split(_ROW)
            if any(_CELL in row for row in rows):
                rows = self._clean_table(rows)
            rows = [self._clean_line(line) for line in rows]
            rows = [row for row in rows if row]
            if not rows:
                continue

            # Bullet glyphs often sit in their own element; attach them to
            # the text that follows instead of storing "•" on its own.
            if len(rows) == 1 and _BULLET.match(rows[0]):
                pending_bullet = rows[0].rstrip(" |") + " "
                continue

            # Rows of the same table stay together on adjacent lines.
            out.append(pending_bullet + "\n".join(rows))
            pending_bullet = ""

        return "\n\n".join(out)

    def _clean_line(self, line: str) -> str:
        line = line.strip()

        if not line:
            return ""
        if _PAGE_NUMBER.match(line) or _TOC_LINK.match(line):
            return ""
        if _RUNNING_HEADER.match(line) or _RUNNING_ITEM.match(line):
            return ""

        # Table rows whose first cell is a bullet: "• | text" -> "• text"
        bullet_row = re.match(r"^([•●▪◦·])\s*\|\s*", line)
        if bullet_row:
            line = bullet_row.group(1) + " " + line[bullet_row.end():]

        return line

    @staticmethod
    def _clean_table(rows: list[str]) -> list[str]:
        """Render one HTML table as aligned " | " rows.

        Filings pad tables with spacer columns and put "$", ")" and "%"
        in cells of their own. Cells are kept at their column positions
        (blank cells included) so a value never slides into a neighbouring
        column; only columns that are empty in every row are dropped.
        """
        # grid[r] is a list of [text, group_id] per column, or a plain
        # string for text that sits in the block outside any cell.
        grid: list = []
        group_id = 0
        for row in rows:
            if _CELL not in row:
                grid.append(row)
                continue
            cells = []
            for raw_cell in row.split(_CELL):
                if raw_cell.strip() == _SPAN.strip() or raw_cell.startswith(_SPAN):
                    # Continuation of the previous cell's colspan.
                    cells.append(["", cells[-1][1] if cells else group_id])
                else:
                    group_id += 1
                    cells.append([raw_cell.strip(), group_id])

            # Glue "$ | 1,234" -> "$1,234" and "(12 | )" -> "(12)".
            texts = [c[0] for c in cells]
            for i, text in enumerate(texts):
                if text in ("$", "€", "£", "("):
                    for j in range(i + 1, len(texts)):
                        if texts[j]:
                            texts[j] = text + texts[j]
                            texts[i] = ""
                            break
                elif text and re.fullmatch(r"\)?%?\)?", text):
                    for j in range(i - 1, -1, -1):
                        if texts[j]:
                            texts[j] = texts[j] + text
                            texts[i] = ""
                            break
            for cell, text in zip(cells, texts):
                cell[0] = text
            grid.append(cells)

        table_rows = [row for row in grid if isinstance(row, list)]
        width = max(len(row) for row in table_rows)

        # How often each column holds a value in a cell that spans one column.
        group_sizes: dict[int, int] = {}
        for row in table_rows:
            for _, gid in row:
                group_sizes[gid] = group_sizes.get(gid, 0) + 1
        occupancy = [0] * width
        for row in table_rows:
            for col, (text, gid) in enumerate(row):
                if text and group_sizes[gid] == 1:
                    occupancy[col] += 1

        # Move each spanning cell's text over the column where its values sit.
        for row in table_rows:
            col = 0
            while col < len(row):
                text, gid = row[col]
                end = col
                while end + 1 < len(row) and row[end + 1][1] == gid:
                    end += 1
                if text and end > col:
                    target = max(range(col, end + 1), key=lambda c: occupancy[c])
                    row[col][0] = ""
                    row[target][0] = text
                col = end + 1

        keep = [
            col for col in range(width)
            if any(col < len(row) and row[col][0] for row in table_rows)
        ]

        rendered = []
        for row in grid:
            if isinstance(row, str):
                rendered.append(row)
                continue
            cells = [row[col][0] if col < len(row) else "" for col in keep]
            while cells and not cells[-1]:
                cells.pop()
            rendered.append(" | ".join(cells) if any(cells) else "")
        return rendered

    def extract_sections(self, soup: BeautifulSoup) -> str:

        return soup.get_text(
            separator="\n",
            strip=True
        )
