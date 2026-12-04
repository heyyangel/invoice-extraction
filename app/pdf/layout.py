"""Geometry-aware document model.

Why this exists
---------------
``page.get_text("text")`` returns PDF *content stream* order, which on these
invoices interleaves columns and frequently emits a table cell's value before
its header (the Tally sample prints ``2,01,600.00 / MTS / 4,500.00 / 44.800``
in reverse). Any regex run over that string is reading noise.

So every pipeline works on this model instead: words carry their bounding box,
words are grouped into *visual* lines by vertical overlap, and lines are read
left-to-right by x-coordinate. That reconstruction is what makes one set of
rules work across all layout families.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Iterator, Literal, Optional

TextSource = Literal["text_layer", "ocr"]


@dataclass(slots=True)
class Word:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def mid_y(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def mid_x(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def height(self) -> float:
        return self.y1 - self.y0


@dataclass(slots=True)
class Line:
    """A visual row: words whose vertical centres align."""

    words: list[Word]
    page_number: int
    # Lazily built, then reused: the label matcher compares against a
    # punctuation-free lowercase form of every word, and recomputing that per
    # candidate label dominated extraction time.
    _compact: Optional[list[str]] = None
    _compact_join: Optional[str] = None

    @property
    def compact_words(self) -> list[str]:
        if self._compact is None:
            self._compact = [
                _COMPACT_RE.sub("", w.text.lower()) for w in self.words
            ]
        return self._compact

    @property
    def compact_join(self) -> str:
        """All compact words concatenated.

        A label can only match a run of consecutive words, and the span search
        joins them without separators -- so any real match is a substring of
        this. One ``in`` test rejects most labels before the quadratic scan.
        """
        if self._compact_join is None:
            self._compact_join = "".join(self.compact_words)
        return self._compact_join

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def x0(self) -> float:
        return min(w.x0 for w in self.words)

    @property
    def x1(self) -> float:
        return max(w.x1 for w in self.words)

    @property
    def y0(self) -> float:
        return min(w.y0 for w in self.words)

    @property
    def y1(self) -> float:
        return max(w.y1 for w in self.words)

    @property
    def mid_y(self) -> float:
        return sum(w.mid_y for w in self.words) / len(self.words)

    def text_after(self, x: float) -> str:
        """Everything on this line starting at or right of ``x``."""
        return " ".join(w.text for w in self.words if w.x0 >= x - 0.5)

    def text_before(self, x: float) -> str:
        return " ".join(w.text for w in self.words if w.x1 <= x + 0.5)

    def words_between(self, x0: float, x1: float) -> list[Word]:
        """Words whose horizontal centre falls inside ``[x0, x1)``."""
        return [w for w in self.words if x0 <= w.mid_x < x1]

    def text_between(self, x0: float, x1: float) -> str:
        return " ".join(w.text for w in self.words_between(x0, x1))

    def cells(self, gap: float = 6.0) -> list[tuple[str, float, float]]:
        """Split the line into ``(text, x0, x1)`` runs separated by whitespace.

        Column separators in these PDFs are plain horizontal gaps; ``gap`` is
        the smallest gap treated as a cell boundary.
        """
        out: list[tuple[str, float, float]] = []
        buf: list[Word] = []
        for word in self.words:
            if buf and word.x0 - buf[-1].x1 > gap:
                out.append((" ".join(w.text for w in buf), buf[0].x0, buf[-1].x1))
                buf = []
            buf.append(word)
        if buf:
            out.append((" ".join(w.text for w in buf), buf[0].x0, buf[-1].x1))
        return out


_COMPACT_RE = re.compile(r"[^a-z0-9]+")


@dataclass(slots=True)
class PageLayout:
    number: int           # 1-based
    width: float
    height: float
    lines: list[Line]
    source: TextSource = "text_layer"
    # Per-page scratch space for memoised lookups (see parties._anchor_positions).
    cache: dict = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)

    @property
    def words(self) -> list[Word]:
        return [w for line in self.lines for w in line.words]

    def lines_below(self, y: float, limit: Optional[int] = None) -> list[Line]:
        found = [ln for ln in self.lines if ln.mid_y > y]
        return found[:limit] if limit else found


@dataclass(slots=True)
class DocumentLayout:
    pages: list[PageLayout] = field(default_factory=list)
    filename: Optional[str] = None

    def __iter__(self) -> Iterator[PageLayout]:
        return iter(self.pages)

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def text(self) -> str:
        return "\n".join(page.text for page in self.pages)

    @property
    def lines(self) -> list[Line]:
        return [line for page in self.pages for line in page.lines]

    @property
    def text_source(self) -> Literal["text_layer", "ocr", "mixed", "none"]:
        sources = {page.source for page in self.pages}
        if not sources:
            return "none"
        if sources == {"text_layer"}:
            return "text_layer"
        if sources == {"ocr"}:
            return "ocr"
        return "mixed"

    @property
    def ocr_pages(self) -> list[int]:
        return [p.number for p in self.pages if p.source == "ocr"]


def build_lines(
    raw_words: Iterable[tuple[float, float, float, float, str]],
    page_number: int,
    tolerance: Optional[float] = None,
) -> list[Line]:
    """Group ``(x0, y0, x1, y1, text)`` tuples into visual lines.

    ``tolerance`` is how far two vertical centres may differ and still count as
    the same row; it defaults to ~45% of the median word height so it adapts to
    the page's font size instead of assuming a point size.
    """
    words = [
        Word(text=w[4], x0=float(w[0]), y0=float(w[1]), x1=float(w[2]), y1=float(w[3]))
        for w in raw_words
        if str(w[4]).strip()
    ]
    if not words:
        return []

    if tolerance is None:
        heights = sorted(w.height for w in words if w.height > 0)
        median = heights[len(heights) // 2] if heights else 8.0
        tolerance = max(1.5, median * 0.45)

    words.sort(key=lambda w: (w.mid_y, w.x0))
    buckets: list[list[Word]] = []
    centres: list[float] = []
    for word in words:
        placed = False
        # Only the most recent few buckets can still be open, but the list is
        # short enough that a linear scan stays cheap and is simpler to read.
        for index in range(len(buckets) - 1, -1, -1):
            if abs(word.mid_y - centres[index]) <= tolerance:
                buckets[index].append(word)
                centres[index] = sum(w.mid_y for w in buckets[index]) / len(buckets[index])
                placed = True
                break
            if centres[index] < word.mid_y - tolerance * 3:
                break
        if not placed:
            buckets.append([word])
            centres.append(word.mid_y)

    lines = []
    for bucket in buckets:
        bucket.sort(key=lambda w: w.x0)
        lines.append(Line(words=bucket, page_number=page_number))
    lines.sort(key=lambda ln: (ln.mid_y, ln.x0))
    return lines


def normalized(text: str) -> str:
    """Lower-cased, whitespace-collapsed form used for label matching."""
    return re.sub(r"\s+", " ", (text or "")).strip().lower()
