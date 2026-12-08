"""Check that each claim of an answer quotes the section it cites."""

import re
from itertools import accumulate

from chapter_and_verse.db import Section
from chapter_and_verse.models import CheckedClaim, Claim, Verdict

# A shorter quote would match almost any section.
MIN_QUOTE_WORDS = 5
# A quote may skip words of the section. Each part it keeps has at least three words,
# and there are at most three parts.
MIN_PART_WORDS = 3
MAX_PARTS = 3
# Added to a quote where it skips words, so a reader sees the gap.
GAP = " ..."
PASSED = {Verdict.VERIFIED, Verdict.VERIFIED_IN_PARTS}
WORD = re.compile(r"\w+")


def words(text: str) -> list[str]:
    # Letters and digits only, in lower case. The Act has curly quotes and long dashes,
    # and a model copies them in its own way.
    return WORD.findall(text.casefold())


def find(part: list[str], text: list[str], start: int) -> int | None:
    # Where the part begins in the text, at or after start. Whole words only.
    for at in range(start, len(text) - len(part) + 1):
        if text[at : at + len(part)] == part:
            return at
    return None


def longest_part(
    quote: list[str], text: list[str], start: int
) -> tuple[int, int] | None:
    # The longest opening of the quote that is in the text at or after start:
    # how many words it has, and where it ends in the text.
    for length in range(len(quote), MIN_PART_WORDS - 1, -1):
        at = find(quote[:length], text, start)
        if at is not None:
            return length, at + length
    return None


def split_into_parts(quote: list[str], text: list[str]) -> list[int] | None:
    # The length of each part. Each part is an unbroken run of the text, and comes
    # after the part before it. None when some words of the quote fit nowhere.
    lengths: list[int] = []
    start = 0
    while quote:
        part = longest_part(quote, text, start)
        if part is None:
            return None
        length, start = part
        lengths.append(length)
        quote = quote[length:]
    return lengths


def show_gaps(quote: str, parts: list[int]) -> str:
    # The quote as the model wrote it, with a mark after each part but the last.
    found = list(WORD.finditer(quote))
    ends = [found[count - 1].end() for count in accumulate(parts[:-1])]
    for end in reversed(ends):
        # The model may have marked the gap itself.
        if not quote[end:].lstrip().startswith(("...", "…")):
            quote = quote[:end] + GAP + quote[end:]
    return quote


def check_claim(claim: Claim, sections: list[Section]) -> CheckedClaim:
    def checked(verdict: Verdict, quote: str = claim.quote) -> CheckedClaim:
        return CheckedClaim(
            text=claim.text, section=claim.section, quote=quote, verdict=verdict
        )

    by_number = {section.number: section for section in sections}
    section = by_number.get(claim.section.strip())
    if section is None:
        return checked(Verdict.UNKNOWN_SECTION)
    quote = words(claim.quote)
    if len(quote) < MIN_QUOTE_WORDS:
        return checked(Verdict.QUOTE_TOO_SHORT)
    parts = split_into_parts(quote, words(section.text))
    if parts is None or len(parts) > MAX_PARTS:
        return checked(Verdict.QUOTE_NOT_FOUND)
    if len(parts) == 1:
        return checked(Verdict.VERIFIED)
    # The reader must see where words were skipped.
    return checked(Verdict.VERIFIED_IN_PARTS, show_gaps(claim.quote, parts))


def verify(claims: list[Claim], sections: list[Section]) -> list[CheckedClaim]:
    return [check_claim(claim, sections) for claim in claims]


def all_verified(checked: list[CheckedClaim]) -> bool:
    # No claims is not an answer. One claim that fails spoils the whole answer.
    return bool(checked) and all(c.verdict in PASSED for c in checked)
