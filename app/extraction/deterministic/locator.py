"""Generic label -> value resolution over a :class:`PageLayout`.

Indian invoices are label-driven: almost every scalar field is printed as
``<label> : <value>``, with the value either to the right on the same visual
line or directly beneath the label in the same column. These two rules, plus a
column-bounded search, cover every layout family in the sample set. Field
modules express themselves purely in terms of label vocabulary, so supporting a
new vendor means adding synonyms, not new traversal code.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Optional, Sequence

from app.normalize.text import fix_ligatures, squeeze, strip_label_punctuation
from app.pdf.layout import DocumentLayout, Line, PageLayout, Word

_SEPARATORS = {":", "-", "–", ".", "", "/"}


@dataclass(slots=True)
class LabelHit:
    """Where a label was found, and what sits to its right."""

    line: Line
    page: PageLayout
    label: str
    label_x0: float
    label_x1: float
    value_inline: Optional[str]

    @property
    def mid_y(self) -> float:
        return self.line.mid_y


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", fix_ligatures(text or "")).strip().lower()


_COMPACT_RE = re.compile(r"[^a-z0-9]+")
_target_cache: dict[str, str] = {}


def _label_target(label: str) -> str:
    """Punctuation-free form of a label, memoised across calls."""
    target = _target_cache.get(label)
    if target is None:
        target = _COMPACT_RE.sub("", fix_ligatures(label or "").lower())
        _target_cache[label] = target
    return target


def _label_token_span(line: Line, label: str) -> Optional[tuple[int, int]]:
    """Index range of the words forming ``label`` on ``line``, if present.

    Matching is done on a punctuation-free join so that spacing and
    punctuation in the PDF ("E - Way Bill No.", "E-Way Bill No.") both hit the
    same synonym. Both sides are memoised: this runs for every label against
    every line, and recomputing the normalisation each time made extraction
    roughly two orders of magnitude slower than it needed to be.
    """
    target = _label_target(label)
    if not target or target not in line.compact_join:
        return None

    compact = line.compact_words
    for start in range(len(compact)):
        buf = ""
        for end in range(start, len(compact)):
            buf += compact[end]
            if buf == target:
                return start, end
            if len(buf) > len(target):
                break
    return None


def label_span_in_line(
    line: Line, labels: Sequence[str]
) -> Optional[tuple[int, int, str]]:
    """``(first_word_index, last_word_index, label)`` for the longest match.

    Working in word indices rather than character offsets is what lets callers
    say "the numbers printed *after* this label" without the arithmetic drifting
    whenever the PDF's word splitting differs from the joined string.
    """
    best: Optional[tuple[int, int, str]] = None
    for label in sorted(set(labels), key=len, reverse=True):
        span = _label_token_span(line, label)
        if span is None:
            continue
        if best is None or len(label) > len(best[2]):
            best = (span[0], span[1], label)
    return best


def find_label(
    pages: Iterable[PageLayout],
    labels: Sequence[str],
    *,
    within_x: Optional[tuple[float, float]] = None,
    max_hits: int = 0,
    all_per_line: bool = False,
) -> list[LabelHit]:
    """All occurrences of any synonym in ``labels``, document order.

    ``labels`` is tried longest-first so that "invoice date" wins over the
    bare "date" synonym when both would match the same line. By default only
    the best match per line is returned; set ``all_per_line`` when two
    side-by-side sections share a row ("Buyer To Party | Ship To Party") and
    both captions are needed to derive the column boundary between them.
    """
    ordered = sorted(set(labels), key=len, reverse=True)
    hits: list[LabelHit] = []
    for page in pages:
        for line in page.lines:
            claimed: list[tuple[int, int]] = []
            for label in ordered:
                span = _label_token_span(line, label)
                if span is None:
                    continue
                start, end = span
                if any(s <= start <= e or s <= end <= e for s, e in claimed):
                    continue
                claimed.append((start, end))
                label_x0 = line.words[start].x0
                label_x1 = line.words[end].x1
                if within_x and not (within_x[0] - 1 <= label_x0 <= within_x[1] + 1):
                    continue
                tail = line.words[end + 1:]
                hits.append(
                    LabelHit(
                        line=line,
                        page=page,
                        label=label,
                        label_x0=label_x0,
                        label_x1=label_x1,
                        value_inline=_clean_value(tail),
                    )
                )
                if not all_per_line:
                    break
            if max_hits and len(hits) >= max_hits:
                return hits
    return hits


def _clean_value(words: Sequence[Word]) -> Optional[str]:
    """Join the words after a label, dropping a leading separator token.

    A result that is itself a field caption is discarded: in a two-column
    header the neighbouring column's label sits exactly where this field's
    value would be, and returning it would fabricate data.
    """
    from app.extraction.deterministic import patterns as P

    tokens = [w.text for w in words]
    while tokens and tokens[0].strip() in _SEPARATORS:
        tokens.pop(0)
    value = strip_label_punctuation(" ".join(tokens))
    if not value:
        return None
    if P.is_label_text(value) or P.starts_with_label(value):
        return None
    return value


def value_right_of(hit: LabelHit, *, stop_at_next_label: bool = True) -> Optional[str]:
    """The inline value, truncated before the next column's label if any.

    Multi-column headers put two labelled fields on one visual line
    ("Invoice No : X   Invoice Date : Y"); without truncation the first field
    would swallow the second.
    """
    if not hit.value_inline:
        return None
    if not stop_at_next_label:
        return hit.value_inline

    tail = [w for w in hit.line.words if w.x0 > hit.label_x1 + 0.5]
    # A ':' that is not the first separator marks the start of the next pair.
    colon_positions = [i for i, w in enumerate(tail) if w.text.strip() == ":"]
    colon_positions = [i for i in colon_positions if i > 0]
    if colon_positions:
        cut = _next_label_start(tail, colon_positions[0])
        tail = tail[:cut]
    return _clean_value(tail)


def _next_label_start(tail: Sequence[Word], colon_index: int) -> int:
    """Index where the *next* field's caption begins, given its ':' position.

    Walking back a fixed number of words guesses wrong in both directions: it
    truncates "SANMATI COAL & COKES PRIVATE LIMITED" and it fails to shed
    "Invoice Date". Instead we test the 1-4 words before the colon against the
    known caption vocabulary and cut at the longest one that matches, leaving
    the value intact when no caption is recognised.
    """
    from app.extraction.deterministic import patterns as P

    best = colon_index
    for length in range(1, 5):
        start = colon_index - length
        if start < 0:
            break
        phrase = " ".join(w.text for w in tail[start:colon_index])
        if P.is_label_text(phrase):
            best = start
    return best


def _is_separator(text: str) -> bool:
    return text.strip() in _SEPARATORS


def label_column_band(hit: LabelHit) -> tuple[float, float]:
    """Horizontal extent of the cell a label occupies on its own line.

    The band runs from the label's left edge to the start of the next cell on
    the same line. Without this, a lookup under "Buyer's Order No" in a
    four-cell header row reaches into the neighbouring column and returns the
    buyer's *name* as the order number.
    """
    left = hit.label_x0 - 4
    right = hit.page.width
    for text, x0, _x1 in hit.line.cells(gap=6.0):
        if x0 > hit.label_x1 + 6:
            right = x0 - 2
            break
    return left, max(right, hit.label_x1 + 6)


def value_below(
    hit: LabelHit,
    *,
    max_lines: int = 2,
    max_gap: float = 30.0,
) -> Optional[str]:
    """The value printed under a column-style label.

    Tally and PDFsharp layouts box their header fields, printing the label on
    one row and the value on the next within the same cell. Only the next few
    rows within the label's own column band are considered, so an empty field
    stays empty instead of absorbing whatever is printed further down.
    """
    from app.extraction.deterministic import patterns as P

    left, right = label_column_band(hit)
    candidates = [
        ln for ln in hit.page.lines
        if ln.mid_y > hit.mid_y + 1 and ln.mid_y - hit.mid_y <= max_gap
    ]
    for line in candidates[:max_lines]:
        text = strip_label_punctuation(squeeze(line.text_between(left, right)))
        if not text:
            continue
        if P.is_label_text(text) or P.starts_with_label(text):
            return None
        return text
    return None


def label_value(
    pages: Iterable[PageLayout],
    labels: Sequence[str],
    *,
    validator=None,
    allow_below: bool = True,
    within_x: Optional[tuple[float, float]] = None,
) -> Optional[str]:
    """First value matching ``labels`` that satisfies ``validator``.

    ``validator`` turns a raw string into the accepted value (or ``None`` to
    reject it), which lets callers demand e.g. "must contain a date" instead of
    taking whatever text happens to follow the label.
    """
    pages = list(pages)
    for hit in find_label(pages, labels, within_x=within_x):
        for raw in (value_right_of(hit), value_below(hit) if allow_below else None):
            if not raw:
                continue
            value = validator(raw) if validator else squeeze(raw)
            if value:
                return value
    return None


def block_below(
    hit: LabelHit,
    *,
    max_lines: int = 12,
    left_margin: Optional[float] = None,
    right_margin: Optional[float] = None,
    stop_predicate=None,
    cell_gap: float = 10.0,
) -> list[Line]:
    """Lines belonging to the block that an anchor introduces.

    Clipping is done by whole *cells*, not by individual words: a company name
    that overruns the column boundary stays intact, while the neighbouring
    block's cells are excluded entirely. Word-level clipping splits a name in
    half and -- because two columns interleave once their words are re-sorted
    by x -- can braid two parties into one unusable string.
    """
    left = hit.label_x0 - 12 if left_margin is None else left_margin
    right = hit.page.width if right_margin is None else right_margin

    collected: list[Line] = []
    for line in hit.page.lines:
        if line.mid_y <= hit.mid_y + 0.5:
            continue

        spans = [
            (x0, x1) for _text, x0, x1 in line.cells(gap=cell_gap)
            if left - 0.5 <= x0 <= right + 0.5
        ]
        words = [
            w for w in line.words
            if any(x0 - 0.5 <= w.x0 <= x1 + 0.5 for x0, x1 in spans)
        ]
        if not words:
            continue

        sub = Line(words=words, page_number=line.page_number)
        if stop_predicate and stop_predicate(sub):
            break
        collected.append(sub)
        if len(collected) >= max_lines:
            break
    return collected


def line_containing(doc: DocumentLayout, needle: str) -> Optional[Line]:
    needle_norm = _normalize(needle)
    for line in doc.lines:
        if needle_norm in _normalize(line.text):
            return line
    return None
