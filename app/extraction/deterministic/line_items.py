"""Goods-table extraction driven by the table's own header row.

Ruling-line table detection fails on the several sample layouts that draw no
internal verticals, so instead we locate the *header row*
("Sl | Description of Goods | HSN/SAC | Quantity | Rate | per | Amount"),
derive a column boundary from each header cell's x-extent, and then assign
every word in the rows beneath to a column by its horizontal centre.

This is robust because the header row is the one thing every goods table in
every family has, and because it degrades gracefully: a column that is absent
from the header is simply never populated.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from app.extraction.deterministic import patterns as P
from app.normalize.numbers import parse_decimal
from app.normalize.text import fix_ligatures, normalize_key, squeeze
from app.pdf.layout import Line, PageLayout
from app.schemas.invoice import LineItem

# Minimum distinct canonical columns before we trust a row as a table header.
_MIN_HEADER_COLUMNS = 3

# Sentinel so a cached ``None`` ("this text is not a column") is distinguished
# from "not cached yet".
_MISSING = object()


@dataclass(slots=True)
class Column:
    key: str
    x0: float
    x1: float
    centre: float
    # The header cell's own text. "Weight(MT)" and "Rate(PMT)" carry the unit
    # of measure in the caption rather than in the data cells.
    header_text: str = ""


@dataclass(slots=True)
class TableHeader:
    page: PageLayout
    columns: list[Column]
    y_top: float
    y_bottom: float

    def column(self, key: str) -> Optional[Column]:
        return next((c for c in self.columns if c.key == key), None)


# Built once at import: normalised synonym -> canonical column key, plus the
# same pairs as a list for the prefix pass. Rebuilding these per header cell
# cost more than the rest of table detection put together.
_EXACT_SYNONYMS: dict[str, str] = {}
_PREFIX_SYNONYMS: list[tuple[str, str]] = []
for _canonical, _synonyms in P.COLUMN_SYNONYMS.items():
    for _synonym in _synonyms:
        _key = normalize_key(_synonym)
        if not _key:
            continue
        _EXACT_SYNONYMS.setdefault(_key, _canonical)
        if len(_key) >= 3:
            _PREFIX_SYNONYMS.append((_key, _canonical))

# Header detection calls this for every cell of every line, so results are
# memoised. The key space is arbitrary document text rather than a fixed
# vocabulary, so the cache is capped and simply stops growing once full --
# the hot entries (real column captions) are inserted first.
_MATCH_CACHE_LIMIT = 4096
_match_cache: dict[str, Optional[str]] = {}


def _match_column(text: str) -> Optional[str]:
    """Map a header cell's text to a canonical column key."""
    key = normalize_key(fix_ligatures(text))
    if not key:
        return None
    cached = _match_cache.get(key, _MISSING)
    if cached is not _MISSING:
        return cached

    result = _EXACT_SYNONYMS.get(key)
    if result is None:
        # Prefix match catches "Amount (Rs.)" and "Quantity(MT)".
        for synonym, canonical in _PREFIX_SYNONYMS:
            if key.startswith(synonym) or (len(key) >= 3 and synonym.startswith(key)):
                result = canonical
                break
    if len(_match_cache) < _MATCH_CACHE_LIMIT:
        _match_cache[key] = result
    return result


def find_table_header(page: PageLayout) -> Optional[TableHeader]:
    """Locate the goods-table header row on a page.

    Header text is often stacked over two rows ("HSN / Code", "Qty. / (M.T.)");
    we merge a following row into the header when it adds no new data but does
    add column vocabulary.
    """
    best: Optional[TableHeader] = None
    for index, line in enumerate(page.lines):
        columns = _columns_from_line(line)
        if len({c.key for c in columns}) < _MIN_HEADER_COLUMNS:
            continue
        if not any(c.key in ("description", "amount", "hsn") for c in columns):
            continue

        y_bottom = line.y1
        # Absorb a stacked second header row.
        for follower in page.lines[index + 1: index + 3]:
            if follower.y0 - y_bottom > line.y1 - line.y0 + 4:
                break
            extra = _columns_from_line(follower)
            known = {c.key for c in columns}
            additions = [c for c in extra if c.key not in known]
            if extra and len(additions) == len(extra):
                columns.extend(additions)
                y_bottom = follower.y1
            else:
                break

        candidate = TableHeader(page=page, columns=_resolve_bounds(columns, page.width),
                                y_top=line.y0, y_bottom=y_bottom)
        if best is None or len(candidate.columns) > len(best.columns):
            best = candidate
    return best


def _columns_from_line(line: Line) -> list[Column]:
    columns: list[Column] = []
    for text, x0, x1 in line.cells(gap=5.0):
        key = _match_column(text)
        if key and not any(c.key == key for c in columns):
            columns.append(Column(
                key=key, x0=x0, x1=x1, centre=(x0 + x1) / 2, header_text=text
            ))
    return columns


def _resolve_bounds(columns: list[Column], page_width: float) -> list[Column]:
    """Expand each header cell into a full-width column band.

    Boundaries sit midway between adjacent header cells. Data is frequently
    right-aligned under a centred header (amounts) or left-aligned under a
    right-aligned header, so a band is far safer than the header's own extent.
    """
    columns = sorted(columns, key=lambda c: c.centre)
    resolved: list[Column] = []
    for index, column in enumerate(columns):
        left = 0.0 if index == 0 else (columns[index - 1].x1 + column.x0) / 2
        right = (
            page_width if index == len(columns) - 1
            else (column.x1 + columns[index + 1].x0) / 2
        )
        resolved.append(Column(
            key=column.key, x0=left, x1=right, centre=column.centre,
            header_text=column.header_text,
        ))
    return resolved


def _is_non_item_row(text: str) -> bool:
    low = fix_ligatures(squeeze(text) or "").lower()
    if not low:
        return True
    return any(marker in low for marker in P.NON_ITEM_ROW_MARKERS)


def _row_has_data(line: Line, header: TableHeader) -> bool:
    """A goods row needs an amount or quantity figure under its column."""
    for key in ("amount", "quantity"):
        column = header.column(key)
        if column and parse_decimal(line.text_between(column.x0, column.x1)) is not None:
            return True
    return False


def extract_line_items(page: PageLayout, header: TableHeader) -> list[LineItem]:
    """Rows beneath ``header`` that carry goods data.

    Continuation lines (a description wrapping onto the next row with no other
    column populated) are folded into the preceding item rather than becoming
    an empty item of their own.
    """
    items: list[LineItem] = []
    description_column = header.column("description")

    for line in page.lines:
        if line.mid_y <= header.y_bottom + 0.5:
            continue
        text = squeeze(line.text) or ""
        if not text:
            continue

        if _is_non_item_row(text):
            # Once the totals block starts, the goods table is over.
            if items:
                break
            continue

        if not _row_has_data(line, header):
            # Possible description continuation.
            if items and description_column:
                extra = squeeze(line.text_between(description_column.x0, description_column.x1))
                others = squeeze(
                    " ".join(
                        w.text for w in line.words
                        if not (description_column.x0 <= w.mid_x < description_column.x1)
                    )
                )
                if extra and not others:
                    items[-1].description = squeeze(
                        f"{items[-1].description or ''} {extra}".strip()
                    )
            continue

        items.append(_row_to_item(line, header))

    return [item for item in items if _item_is_meaningful(item)]


def _item_is_meaningful(item: LineItem) -> bool:
    """A row needs an identity (description/HSN) or a non-zero figure."""
    if item.description or item.hsn_sac:
        return True
    return any(
        value is not None and value != 0
        for value in (item.quantity, item.amount, item.rate)
    )


def _cell(line: Line, header: TableHeader, key: str) -> Optional[str]:
    column = header.column(key)
    if column is None:
        return None
    return squeeze(line.text_between(column.x0, column.x1))


def _row_to_item(line: Line, header: TableHeader) -> LineItem:
    item = LineItem()

    spill = ""
    serial = _cell(line, header, "serial")
    if serial:
        match = re.match(r"^(\d{1,3})\b", serial.strip())
        if match:
            item.serial_number = int(match.group(1))
            # A narrow serial column catches the first word of the description
            # when the description starts left of the header caption's band
            # ("1 Imported" under "Sl"); carry the remainder across.
            spill = serial.strip()[match.end():].strip()
        else:
            spill = serial.strip()

    description = _cell(line, header, "description")
    if spill and description:
        # Only ever *prepend* to a description the table already carries. A
        # table whose serial column holds identifiers instead (e-way bill /
        # container numbers, with the goods named in the header) must keep an
        # empty description so the header backfill can supply the real one.
        description = f"{spill} {description}".strip()
    if description:
        # A leading serial number bleeds into the description when the table
        # has no separate serial column.
        description = re.sub(r"^\d{1,3}[.)]?\s+", "", description)
        item.description = squeeze(fix_ligatures(description))

    hsn = _cell(line, header, "hsn")
    if hsn:
        match = P.HSN_RE.search(hsn)
        item.hsn_sac = match.group(1) if match else None

    quantity_text = _cell(line, header, "quantity")
    if quantity_text:
        item.quantity = parse_decimal(_strip_unit(quantity_text))
        unit = P.UNIT_RE.search(quantity_text)
        if unit:
            item.unit = unit.group(1).upper()

    unit_text = _cell(line, header, "unit")
    if unit_text and not item.unit:
        unit = P.UNIT_RE.search(unit_text)
        item.unit = unit.group(1).upper() if unit else (squeeze(unit_text) or None)

    if item.unit is None:
        # "Weight(MT)" / "Rate(PMT)" put the unit in the caption.
        for key in ("quantity", "unit", "rate"):
            column = header.column(key)
            if column is None:
                continue
            found = P.UNIT_RE.search(column.header_text)
            if found:
                item.unit = found.group(1).upper()
                break

    item.rate = parse_decimal(_strip_unit(_cell(line, header, "rate") or ""))
    item.amount = parse_decimal(_strip_unit(_cell(line, header, "amount") or ""))

    for key, rate_attr, amount_attr in (
        ("cgst", "cgst_rate", "cgst_amount"),
        ("sgst", "sgst_rate", "sgst_amount"),
        ("igst", "igst_rate", "igst_amount"),
    ):
        text = _cell(line, header, key)
        if not text:
            continue
        numbers = [parse_decimal(t) for t in text.split()]
        numbers = [n for n in numbers if n is not None]
        if len(numbers) >= 2:
            setattr(item, rate_attr, numbers[0])
            setattr(item, amount_attr, numbers[-1])
        elif numbers:
            setattr(item, amount_attr, numbers[0])

    if item.description and len(item.description) > 300:
        item.description = item.description[:300]
    return item


def _strip_unit(text: str) -> str:
    """Drop a unit of measure so "44.800 MTS" parses as a number."""
    return P.UNIT_RE.sub("", text or "").strip()


def extract_truck_numbers(page: PageLayout, header: TableHeader) -> list[str]:
    """Registration numbers printed in a goods table's own "Truck No" column.

    Some layouts carry the vehicle only inside the table, where the stacked
    two-row header ("Truck" / "No") keeps the normal label lookup from firing.
    """
    column = header.column("truck")
    if column is None:
        return []
    found: list[str] = []
    for line in page.lines:
        if line.mid_y <= header.y_bottom + 0.5:
            continue
        if _is_non_item_row(line.text):
            if found:
                break
            continue
        cell = squeeze(line.text_between(column.x0, column.x1)) or ""
        for match in P.VEHICLE_RE.finditer(cell.upper()):
            token = match.group(1)
            if P.looks_like_vehicle(token) and token not in found:
                found.append(re.sub(r"[\s-]", "", token))
    return found
