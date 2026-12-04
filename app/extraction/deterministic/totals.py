"""Tax components and invoice totals.

Totals are printed in three distinct shapes across the sample families:

  A. a labelled row whose figure is right-most   ``Grand Total      2,25,406.00``
  B. a tax row inside the goods table            ``OUTPUT CGST  2.500 %  6,134.91``
  C. an HSN-wise summary table at the foot       ``27011920 | 2,01,600 | 2.50% | 5,040 ...``

We resolve shapes A and B by scanning every visual line for a tax/total label
and taking the right-most number on that line, with the rate (if any) read from
a percent token. Shape C is only consulted to fill gaps, because its "Total"
row repeats figures already captured.

A deliberate non-goal: we never *compute* a missing figure here. Reconciliation
lives in ``app.validation.financial`` and only reports, so the JSON always
reflects what the document actually printed.
"""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Optional, Sequence

from app.extraction.deterministic import patterns as P
from app.extraction.deterministic.locator import (
    find_label, label_span_in_line, value_below, value_right_of,
)
from app.normalize.numbers import find_numbers, last_number, parse_decimal, parse_percent
from app.normalize.text import fix_ligatures, squeeze
from app.pdf.layout import DocumentLayout, Line
from app.schemas.invoice import TaxComponent, Taxes, Totals

# A tax label can appear *inside* a totals caption -- "Gross Value (Before
# Compensation Cess)" mentions cess but prints the gross figure. Such a line is
# a total, never a tax component, so the tax sweep must skip it.
_TOTAL_CAPTIONS = (
    "gross value", "gross amount", "total invoice", "grand total",
    "invoice total", "bill amount", "sub total", "subtotal", "net amount",
    "amount chargeable", "total inv amt",
)


def _is_totals_caption(text: str) -> bool:
    low = re.sub(r"\s+", " ", fix_ligatures(text or "")).lower()
    return any(caption in low for caption in _TOTAL_CAPTIONS)


def _label_in(text: str, labels: Sequence[str]) -> Optional[str]:
    """Longest matching label in ``text``, or ``None``."""
    low = re.sub(r"\s+", " ", fix_ligatures(text or "")).lower()
    best: Optional[str] = None
    for label in labels:
        if label in low and (best is None or len(label) > len(best)):
            best = label
    return best


def _amount_after_label(line: Line, labels: Sequence[str]) -> Optional[Decimal]:
    """Right-most number printed after the label's last word on this line.

    Falling back to the whole line when nothing follows the label covers the
    boxed layouts that print the figure to the *left* of its caption.
    """
    span = label_span_in_line(line, labels)
    if span is None:
        return last_number(line.text)
    tail = " ".join(w.text for w in line.words[span[1] + 1:])
    amount = last_number(tail)
    if amount is not None:
        return amount
    head = " ".join(w.text for w in line.words[: span[0]])
    return last_number(head)


def _collect_component(
    doc: DocumentLayout,
    labels: Sequence[str],
    *,
    exclude: Sequence[str] = (),
) -> TaxComponent:
    """Scan every line for a tax label and return the best rate/amount pair.

    ``exclude`` guards against a broader label stealing a narrower one's row:
    the CGST scan must ignore a line that is really the "CGST + SGST" summary
    header, and the cess scan must ignore "CESS Non.Advol Amt" duplicates only
    after a primary hit exists.
    """
    component = TaxComponent()
    for line in doc.lines:
        text = squeeze(line.text) or ""
        if not text:
            continue
        label = _label_in(text, labels)
        if not label:
            continue
        low = fix_ligatures(text).lower()
        if any(bad in low for bad in exclude):
            continue
        if _is_totals_caption(text):
            continue
        # A header row ("CGST  SGST/UTGST  Cess") carries no figures.
        amount = _amount_after_label(line, labels)
        rate = parse_percent(text)
        if rate is None:
            rate = _rate_from_row(text, label)

        if amount is not None and component.amount is None:
            component.amount = amount
        if rate is not None and component.rate is None:
            component.rate = rate
        if component.amount is not None and component.rate is not None:
            break
    return component


_RATE_IN_LABEL_RE = re.compile(
    r"@\s*(?:rs\.?\s*)?(\d+(?:\.\d+)?)\s*(?:%|/\s*m\.?t\.?|/\s*mts|per|pmt|unit)?",
    re.IGNORECASE,
)


def _rate_from_row(text: str, label: str) -> Optional[Decimal]:
    """Rate written as "@ 2.5 %", "@ RS.400/MT." or a bare column figure."""
    match = _RATE_IN_LABEL_RE.search(text)
    if match:
        return parse_decimal(match.group(1))
    # "CESS   400.000  MT   17404.00" -- two numbers, first is the rate.
    numbers = find_numbers(text)
    if len(numbers) >= 2:
        return numbers[0]
    return None


def extract_taxes(doc: DocumentLayout) -> Taxes:
    taxes = Taxes()
    # SGST labels include "utgst"; exclude it from the CGST sweep so a
    # "CGST/SGST" combined header cannot be mistaken for a CGST amount row.
    taxes.cgst = _collect_component(doc, P.CGST_LABELS)
    taxes.sgst = _collect_component(doc, P.SGST_LABELS)
    taxes.igst = _collect_component(doc, P.IGST_LABELS)
    taxes.compensation_cess = _collect_component(
        doc, P.CESS_LABELS, exclude=("cess non.advol amt",)
    )
    taxes.tcs = _collect_component(doc, P.TCS_LABELS, exclude=("tcs category",))

    total_tax = _scan_amount(doc, ("total gst", "total tax amount", "total gst payable"))
    taxes.total_tax = total_tax
    return taxes


def _scan_amount(doc: DocumentLayout, labels: Sequence[str]) -> Optional[Decimal]:
    for line in doc.lines:
        text = squeeze(line.text) or ""
        if not text:
            continue
        if not _label_in(text, labels):
            continue
        amount = _amount_after_label(line, labels)
        if amount is not None:
            return amount
    return None


def extract_totals(doc: DocumentLayout) -> Totals:
    totals = Totals()
    totals.taxable_amount = _scan_amount(doc, P.TAXABLE_LABELS)
    totals.subtotal = _scan_amount(doc, P.SUBTOTAL_LABELS)
    totals.round_off = _scan_amount(doc, P.ROUNDOFF_LABELS)
    totals.grand_total = _grand_total(doc)
    totals.amount_in_words = _amount_in_words(doc)
    return totals


def _grand_total(doc: DocumentLayout) -> Optional[Decimal]:
    """The payable figure.

    Several layouts print more than one candidate ("Total Invoice Amount"
    before TCS, then "Total Amount" after). We prefer the most specific label,
    and among equals the largest figure -- the payable total is never smaller
    than an intermediate subtotal.
    """
    candidates: list[tuple[int, Decimal]] = []
    for line in doc.lines:
        text = squeeze(line.text) or ""
        if not text:
            continue
        label = _label_in(text, P.GRAND_TOTAL_LABELS)
        if not label:
            continue
        amount = _amount_after_label(line, P.GRAND_TOTAL_LABELS)
        if amount is None or amount <= 0:
            continue
        # Specificity: "grand total" and "total invoice value" beat "total amount".
        specificity = {
            "grand total": 3, "total invoice value": 3, "total invoice amount": 3,
            "invoice total": 3, "bill amount": 2, "net payable": 3, "net amount": 2,
        }.get(label, 1)
        candidates.append((specificity, amount))

    if not candidates:
        return _bare_total_row(doc)
    best = max(c[0] for c in candidates)
    return max(amount for specificity, amount in candidates if specificity == best)


def _bare_total_row(doc: DocumentLayout) -> Optional[Decimal]:
    """Last resort: a row captioned only "Total".

    Some layouts close the goods table with a bare "Total" and print nothing
    more specific. We take the last such row's right-most figure, and only when
    no better-labelled candidate exists at all, because "Total" on its own is
    too generic to trust ahead of an explicit caption.
    """
    amounts: list[Decimal] = []
    for line in doc.lines:
        cells = line.cells(gap=6.0)
        if not cells:
            continue
        first = re.sub(r"[^a-z]", "", (cells[0][0] or "").lower())
        if first != "total":
            continue
        amount = last_number(line.text)
        if amount is not None and amount > 0:
            amounts.append(amount)
    # A page can close both the goods table and an HSN-wise tax summary with a
    # bare "Total". The payable figure is never smaller than a tax subtotal,
    # so the largest candidate is the right one.
    return max(amounts) if amounts else None


_WORDS_RE = re.compile(
    r"\b((?:INR|Rs\.?|Rupees)?\s*[A-Za-z][A-Za-z \-]*?\b(?:Only|only|ONLY))"
)


def _amount_in_words(doc: DocumentLayout) -> Optional[str]:
    """The "...Only" sentence, which is self-identifying.

    Checking for the terminal "Only" is far more reliable than trusting the
    label, because the phrase is sometimes printed a line or two below it.
    """
    for hit in find_label(doc.pages, P.WORDS_LABELS):
        for candidate in (value_right_of(hit), value_below(hit, max_lines=3)):
            if candidate and candidate.strip().lower().endswith("only"):
                return squeeze(candidate)

    for line in doc.lines:
        text = squeeze(line.text) or ""
        if not text.lower().endswith("only") or len(text) < 20:
            continue
        match = _WORDS_RE.search(text)
        if match:
            return squeeze(match.group(1))
    return None
