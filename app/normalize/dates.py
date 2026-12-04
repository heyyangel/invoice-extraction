"""Date normalisation.

The samples alone contain ``03/Dec/2025``, ``06/Jul/2025``, ``01/12/2025``,
``1-Jun-25``, ``08-Feb-2024`` and ``05-08-2025``. We normalise to ISO-8601 and
always keep the raw string alongside.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Optional

# Ordered: unambiguous (named-month) formats first, then day-first numerics.
# India is day-first, so %d/%m precedes %m/%d everywhere.
_FORMATS = (
    "%d/%b/%Y", "%d-%b-%Y", "%d %b %Y", "%d.%b.%Y",
    "%d/%B/%Y", "%d-%B-%Y", "%d %B %Y",
    "%d/%b/%y", "%d-%b-%y", "%d %b %y",
    "%Y-%m-%d", "%Y/%m/%d",
    "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y",
    "%d/%m/%y", "%d-%m-%y", "%d.%m.%y",
)

DATE_RE = re.compile(
    r"\b(\d{1,2}[-/. ](?:\d{1,2}|[A-Za-z]{3,9})[-/. ]\d{2,4}"
    r"|\d{4}[-/]\d{1,2}[-/]\d{1,2})\b"
)


def parse_date(value: Optional[str]) -> Optional[date]:
    """Parse one date string. Returns ``None`` if no format matches."""
    if not value:
        return None
    text = str(value).strip().strip(":,;").strip()
    if not text:
        return None
    # Drop a trailing time component ("01/12/2025 07:36:00 PM").
    text = re.split(r"\s+\d{1,2}:\d{2}", text)[0].strip()

    for fmt in _FORMATS:
        try:
            parsed = datetime.strptime(text, fmt).date()
        except ValueError:
            continue
        # Two-digit years: strptime maps 69-99 to 19xx, which is never right
        # on a GST-era invoice.
        if "%y" in fmt and parsed.year < 2000:
            parsed = parsed.replace(year=parsed.year + 100)
        return parsed
    return None


def to_iso(value: Optional[str]) -> Optional[str]:
    parsed = parse_date(value)
    return parsed.isoformat() if parsed else None


def find_date(text: Optional[str]) -> Optional[str]:
    """First date-looking token in a string, returned raw."""
    if not text:
        return None
    match = DATE_RE.search(text)
    return match.group(1) if match else None


def normalize_date_field(text: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """Return ``(iso_date, raw_date)`` for a free-text fragment."""
    if not text:
        return None, None
    raw = find_date(text) or text.strip()
    return to_iso(raw), raw or None
