"""Numeric normalisation for Indian invoice formatting.

Handles lakh/crore grouping ("2,01,600.00"), currency symbols and glyphs that
survive PDF extraction as mojibake, trailing CR/DR markers, parenthesised
negatives and percent signs.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Optional

# Rupee sign, plus the mojibake PyMuPDF yields for it in some Tally fonts.
_CURRENCY = "\u20b9\u0930\u0073\u002e\u012b"
_STRIP_RE = re.compile(r"[\u20b9\u00a0\s]|(?i:rs\.?|inr)|\u012b")

# A number with optional Indian or Western grouping and optional decimals.
# The grouped branch requires at least one comma group; without that, the
# alternation would match "275" out of "275730.00" and leave "730.00" behind,
# silently turning a grand total of 275730.00 into 730.00.
NUMBER_RE = re.compile(
    r"-?\(?\s*(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?\s*\)?-?"
)

# Only treat as a quantity/amount if it has digits; guards against "-" cells.
_HAS_DIGIT = re.compile(r"\d")


def parse_decimal(value: object) -> Optional[Decimal]:
    """Parse one Indian-formatted number into a Decimal, or ``None``.

    Returns ``None`` rather than raising: a cell we cannot read is a missing
    value, not a crash.
    """
    if value is None:
        return None
    if isinstance(value, (int, Decimal)):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(str(value))

    text = str(value).strip()
    if not text or not _HAS_DIGIT.search(text):
        return None

    negative = False
    # (1,234.00) and 1,234.00- both mean negative in accounting output.
    if text.startswith("(") and text.endswith(")"):
        negative, text = True, text[1:-1]
    text = text.strip()
    if text.endswith("-"):
        negative, text = True, text[:-1]
    if text.startswith("-"):
        negative, text = True, text[1:]

    # CR/DR suffixes.
    upper = text.upper()
    if upper.endswith("CR"):
        text = text[:-2]
    elif upper.endswith("DR"):
        negative, text = True, text[:-2]

    text = _STRIP_RE.sub("", text).replace("%", "").strip()
    text = text.replace(",", "")
    if not text or not _HAS_DIGIT.search(text):
        return None
    # Reject anything left with stray non-numeric characters -- better a null
    # than a silently wrong figure.
    if not re.fullmatch(r"\d*\.?\d*", text):
        return None

    try:
        result = Decimal(text)
    except InvalidOperation:
        return None
    return -result if negative else result


def find_numbers(text: str) -> list[Decimal]:
    """All parseable numbers in a string, left to right."""
    out: list[Decimal] = []
    for match in NUMBER_RE.finditer(text or ""):
        parsed = parse_decimal(match.group())
        if parsed is not None:
            out.append(parsed)
    return out


def last_number(text: str) -> Optional[Decimal]:
    """The right-most number in a string.

    Invoice total rows put the figure last ("Grand Total   2,25,406.00"), so
    this is the useful default for label->amount resolution.
    """
    numbers = find_numbers(text)
    return numbers[-1] if numbers else None


def parse_percent(text: str) -> Optional[Decimal]:
    """A percentage appearing in a label such as ``CGST @ 2.50%``."""
    match = re.search(r"(\d+(?:\.\d+)?)\s*%", text or "")
    if match:
        return parse_decimal(match.group(1))
    return None
