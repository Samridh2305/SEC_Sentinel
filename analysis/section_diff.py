"""Exact, paragraph-level comparison of one section in two filings.

Done in code, not by a model, so "added", "removed" and "unchanged" are
facts: every paragraph not reported as changed is identical in both filings.
"""
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Literal

from db.models.filing_chunk import FilingChunk

# Paired as one reworded paragraph when at least this similar.
SIMILAR_ENOUGH = 0.5
# Unchanged words kept around each edit when showing a reworded paragraph.
CONTEXT_WORDS = 12
# Shorter text, such as one word, is found anywhere, so it never counts as
# moved from elsewhere.
MIN_MOVED_WORDS = 6
# The longest overlap the chunker leaves between neighbouring chunks.
MAX_OVERLAP = 400


@dataclass(frozen=True)
class Paragraph:
    text: str
    # The stored chunk the paragraph starts in, for its citation.
    chunk: FilingChunk


@dataclass(frozen=True)
class Change:
    kind: Literal["added", "removed", "modified"]
    previous: Paragraph | None
    current: Paragraph | None
    # The paragraph with new text in {+ +} and deleted text in [- -].
    marked_text: str


@dataclass
class SectionDiff:
    changes: list[Change] = field(default_factory=list)
    unchanged: int = 0
    # Paragraphs that only changed position.
    moved: int = 0

    def count(self, kind: str) -> int:
        return sum(change.kind == kind for change in self.changes)


def rebuild_paragraphs(chunks: list[FilingChunk]) -> list[Paragraph]:
    """Undo the chunking: remove the overlaps and split into paragraphs."""
    text = ""
    spans = []  # (start, end, chunk): where each chunk lies in the text
    for chunk in chunks:
        overlap = next(
            (
                size for size in range(min(len(chunk.text), MAX_OVERLAP), 0, -1)
                if text.endswith(chunk.text[:size])
            ),
            0,
        )
        if text and not overlap:
            text += "\n\n"
        spans.append((len(text) - overlap, len(text) - overlap + len(chunk.text), chunk))
        text += chunk.text[overlap:]

    paragraphs: list[Paragraph] = []
    for match in re.finditer(r"[^\n]+(?:\n[^\n]+)*", text):
        piece = match[0].strip()
        if not piece:
            continue
        # A page break can cut a paragraph in two; the second part then
        # starts mid-sentence, in lower case.
        if paragraphs and piece[0].islower():
            last = paragraphs[-1]
            paragraphs[-1] = Paragraph(f"{last.text} {piece}", last.chunk)
            continue
        # The first chunk the paragraph starts in, also within an overlap.
        chunk = next(
            c for start, end, c in spans if start <= match.start() < end
        )
        paragraphs.append(Paragraph(piece, chunk))
    return paragraphs


def diff_paragraphs(
    previous: list[Paragraph], current: list[Paragraph]
) -> SectionDiff:
    old = [_normalize(p.text) for p in previous]
    new = [_normalize(p.text) for p in current]

    result = SectionDiff()
    removed: list[int] = []
    added: list[int] = []
    # Where each previous paragraph sits in the current filing, for ordering.
    position = {}
    matcher = SequenceMatcher(None, old, new, autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            result.unchanged += i2 - i1
            position.update({i: j1 + i - i1 for i in range(i1, i2)})
            continue
        removed += range(i1, i2)
        added += range(j1, j2)
        position.update({i: j1 - 0.5 for i in range(i1, i2)})

    # Text that only moved somewhere else is unchanged.
    for j in list(added):
        if new[j] in (old[i] for i in removed):
            i = next(i for i in removed if old[i] == new[j])
            removed.remove(i)
            added.remove(j)
            result.moved += 1

    # Pair the most similar remaining paragraphs as rewordings.
    old_text, new_text = " ".join(old), " ".join(new)
    candidates = sorted(
        (
            (ratio, i, j)
            for i in removed
            for j in added
            if SequenceMatcher(None, old[i], new[j]).quick_ratio() >= SIMILAR_ENOUGH
            for ratio in [SequenceMatcher(None, old[i], new[j]).ratio()]
            if ratio >= SIMILAR_ENOUGH
        ),
        reverse=True,
    )
    changes: list[tuple[float, Change]] = []
    for _, i, j in candidates:
        if i in removed and j in added:
            removed.remove(i)
            added.remove(j)
            marked = word_diff(
                previous[i].text, current[j].text, old_text, new_text
            )
            # Its only edits moved sentences to or from other paragraphs.
            if "{+" not in marked and "[-" not in marked:
                result.moved += 1
                continue
            changes.append(
                (j, Change("modified", previous[i], current[j], marked))
            )

    # A paragraph that was split, merged or reordered keeps sentences that
    # still exist elsewhere in the other filing; mark only the others.
    for j in added:
        marked = _mark_sentences(current[j].text, old_text, "{+", "+}")
        if marked is None:
            result.moved += 1
        else:
            changes.append((j, Change("added", None, current[j], marked)))
    for i in removed:
        marked = _mark_sentences(previous[i].text, new_text, "[-", "-]")
        if marked is None:
            result.moved += 1
        else:
            changes.append(
                (position[i], Change("removed", previous[i], None, marked))
            )
    result.changes = [change for _, change in sorted(changes, key=lambda c: c[0])]
    return result


def word_diff(
    old: str, new: str, old_filing: str = "", new_filing: str = ""
) -> str:
    """The new paragraph with its edits marked and long unchanged runs cut.

    With the full text of both filings, an edit that only moved a sentence
    from or to another paragraph is not marked as new or deleted.
    """
    old_words = old.split()
    new_words = new.split()
    parts = []
    opcodes = SequenceMatcher(
        None, old_words, new_words, autojunk=False
    ).get_opcodes()
    for index, (op, i1, i2, j1, j2) in enumerate(opcodes):
        if op == "equal":
            words = new_words[j1:j2]
            if len(words) > 2 * CONTEXT_WORDS:
                head = words[:CONTEXT_WORDS] if index > 0 else []
                tail = words[-CONTEXT_WORDS:] if index < len(opcodes) - 1 else []
                words = head + ["…"] + tail
            parts.append(" ".join(words))
            continue
        if i2 > i1:
            deleted = " ".join(old_words[i1:i2])
            # None: every sentence still exists elsewhere, so leave it out.
            parts.append(
                _mark_sentences(deleted, new_filing, "[-", "-]") or ""
            )
        if j2 > j1:
            inserted = " ".join(new_words[j1:j2])
            # None: it moved here, so show it as ordinary text.
            parts.append(
                _mark_sentences(inserted, old_filing, "{+", "+}") or inserted
            )
    return " ".join(part for part in parts if part)


def _mark_sentences(
    text: str, other_filing: str, start: str, end: str
) -> str | None:
    """Marks the sentences missing from the other filing; None if none are."""
    sentences = re.split(r"(?<=[.!?;])\s+", text)
    missing = [
        sentence for sentence in sentences
        if len(sentence.split()) < MIN_MOVED_WORDS
        or _normalize(sentence) not in other_filing
    ]
    if not missing:
        return None
    if len(missing) == len(sentences):
        return f"{start}{text}{end}"
    return " ".join(
        f"{start}{sentence}{end}" if sentence in missing else sentence
        for sentence in sentences
    )


def _normalize(text: str) -> str:
    text = text.replace("’", "'").replace("‘", "'")
    text = text.replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", text).strip()
