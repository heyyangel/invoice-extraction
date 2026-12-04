"""Text clean-up helpers shared by both pipelines."""
from __future__ import annotations

import re
from typing import Iterable, Optional

_WS_RE = re.compile(r"[ \t\u00a0]+")
_LABEL_TAIL_RE = re.compile(r"^[\s:\-\u2013]+|[\s:\-\u2013]+$")

# Some PDF fonts in the samples drop the dotted "i" (Crystal Reports emits
# "Compensaton" for "Compensation"). Regexes therefore use tolerant patterns
# rather than relying on this being repaired, but we expose the fix for
# display strings.
_LIGATURE_FIXES = {
    "Compensaton": "Compensation",
    "notfcaton": "notification",
    "Registraton": "Registration",
    "Certfcate": "Certificate",
}


def squeeze(text: Optional[str]) -> Optional[str]:
    """Collapse runs of whitespace; return ``None`` for anything empty."""
    if text is None:
        return None
    cleaned = _WS_RE.sub(" ", str(text)).strip()
    return cleaned or None


def strip_label_punctuation(text: Optional[str]) -> Optional[str]:
    if text is None:
        return None
    return squeeze(_LABEL_TAIL_RE.sub("", str(text)))


def fix_ligatures(text: Optional[str]) -> Optional[str]:
    if not text:
        return text
    for broken, fixed in _LIGATURE_FIXES.items():
        text = text.replace(broken, fixed)
    return text


def join_lines(lines: Iterable[str], separator: str = ", ") -> Optional[str]:
    """Join address lines, dropping blanks and duplicate consecutive lines."""
    out: list[str] = []
    for line in lines:
        cleaned = squeeze(line)
        if not cleaned:
            continue
        cleaned = cleaned.rstrip(",")
        if out and out[-1].lower() == cleaned.lower():
            continue
        out.append(cleaned)
    return separator.join(out) if out else None


def normalize_key(text: str) -> str:
    """Normalise a label for comparison: lowercase, alphanumerics only."""
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())
