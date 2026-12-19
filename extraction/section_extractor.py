import re

from exceptions.custom_exceptions import BadRequestException
from models.section_match import SectionMatch
from services.classes import FORM_CONFIG, PART_PATTERN


def _normalize_key(raw: str) -> str:
    """'ITEM\xa01A.' -> 'item 1a.'"""
    return re.sub(r"\s+", " ", raw).strip().lower()


class SectionExtractor:

    def _get_filing_config(
            self,
            form_type: str
    ):
        config = FORM_CONFIG.get(form_type)
        if config is None:
            raise BadRequestException(
                f"Unsupported form type: {form_type}"
            )
        return config

    def extract_sections(
        self,
        text: str,
        form_type: str
    ) -> dict[str, str]:

        config = self._get_filing_config(form_type)

        pattern = config["pattern"]
        section_names = config["sections"]

        matches = self._find_matches(text, pattern, form_type)

        real_matches = self._select_real_matches(
            matches,
            len(text)
        )

        sections = self._slice_sections(
            text,
            real_matches,
            section_names
        )

        return sections

    def _find_matches(
            self,
            text: str,
            pattern,
            form_type: str
    ) -> list[SectionMatch]:
        # Patterns are anchored to the start of a line, so cross-references
        # inside sentences ("see Part II, Item 1A") are never treated as
        # headings.

        # 10-K and 8-K
        if form_type != "10-Q":
            return [
                SectionMatch(
                    match=match,
                    lookup_key=_normalize_key(match.group())
                )
                for match in pattern.finditer(text)
            ]

        # 10-Q: item numbers repeat in Part I and Part II, so prefix each
        # item with the most recent PART heading.
        events = [("part", m) for m in PART_PATTERN.finditer(text)]
        events += [("item", m) for m in pattern.finditer(text)]
        events.sort(key=lambda event: event[1].start())

        current_part = None
        matches = []

        for event_type, match in events:

            if event_type == "part":
                current_part = _normalize_key(
                    f"part {match.group('part')}"
                )
                continue

            if current_part is None:
                continue

            matches.append(
                SectionMatch(
                    match=match,
                    lookup_key=(
                        f"{current_part} {_normalize_key(match.group())}"
                    )
                )
            )

        return matches

    def _select_real_matches(
        self,
        matches: list[SectionMatch],
        text_length: int
    ) -> list[SectionMatch]:
        """Pick the real heading for each item.

        A filing mentions each item several times: in the table of
        contents, in running page headers and in the body. For every
        occurrence we measure how much text it owns, i.e. the distance to
        the next heading of a *different* item. TOC entries own a few
        characters; the body heading owns the whole section (repeated
        page headers of the same item fall inside it). The occurrence
        owning the most text wins.

        Items are resolved in the order they are first listed (the TOC
        order), and each item's heading must come after the previous
        item's heading. This stops the last TOC entry, which "owns" the
        cover page text up to Item 1, from beating a short real section
        such as "Item 16. Form 10-K Summary. None."
        """
        if not matches:
            return []

        matches = sorted(matches, key=lambda m: m.match.start())

        candidates: dict[str, list[tuple[int, SectionMatch]]] = {}

        for i, current in enumerate(matches):

            end = text_length
            for following in matches[i + 1:]:
                if following.lookup_key != current.lookup_key:
                    end = following.match.start()
                    break

            span = end - current.match.start()
            # dict preserves insertion order = order of first appearance
            candidates.setdefault(current.lookup_key, []).append(
                (span, current)
            )

        real_matches = []
        last_start = -1

        for options in candidates.values():

            after_previous = [
                option for option in options
                if option[1].match.start() > last_start
            ]
            if not after_previous:
                continue

            # Longest span wins; on a tie prefer the later occurrence.
            _, chosen = max(
                after_previous,
                key=lambda option: (option[0], option[1].match.start())
            )

            real_matches.append(chosen)
            last_start = chosen.match.start()

        return real_matches

    def _slice_sections(
        self,
        text: str,
        matches: list[SectionMatch],
        section_names: dict[str, str]
    ) -> dict[str, str]:

        sections: dict[str, str] = {}

        for i, current in enumerate(matches):

            start = current.match.start()

            if i == len(matches) - 1:
                end = len(text)
            else:
                end = matches[i + 1].match.start()

            section_text = text[start:end].strip()

            if not section_text:
                continue

            section_name = section_names.get(
                current.lookup_key,
                current.lookup_key.title()
            )

            # Never let two sections overwrite each other.
            unique_name = section_name
            suffix = 2
            while unique_name in sections:
                unique_name = f"{section_name} ({suffix})"
                suffix += 1

            sections[unique_name] = section_text

        return sections
