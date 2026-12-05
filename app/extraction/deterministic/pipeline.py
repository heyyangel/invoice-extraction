"""Flow 1 orchestration: rule-based extraction, no LLM anywhere in this path.

Page grouping
-------------
A multi-page PDF may be (a) one invoice plus annexures (an e-way bill print),
(b) one invoice continuing across pages, or (c) several distinct invoices.
We decide per page: a page that carries a goods-table header *and* an invoice
number different from the one before it starts a new invoice; anything else is
folded into the current one. That keeps the e-way-bill annexures in the Tally
and PDFsharp samples from being emitted as duplicate invoices, while still
supporting genuinely multi-invoice files.
"""
from __future__ import annotations

import logging
import time
from typing import Optional

from app.config import Settings, get_settings
from app.extraction.deterministic import header as header_mod
from app.extraction.deterministic import line_items as items_mod
from app.extraction.deterministic import patterns as P
from app.extraction.deterministic.parties import extract_parties
from app.extraction.deterministic.totals import extract_taxes, extract_totals
from app.extraction.deterministic.transport import extract_transport
from app.extraction.deterministic.locator import label_value
from app.normalize.text import fix_ligatures, squeeze
from app.pdf.layout import DocumentLayout, PageLayout
from app.pdf.loader import load_document
from app.schemas.invoice import (
    ExtractionMeta, ExtractionResult, InvoiceDocument, LineItem,
)
from app.validation.financial import validate_invoice

logger = logging.getLogger(__name__)


def _is_annexure(page: PageLayout) -> bool:
    """True when a page is an e-way-bill style annexure, not an invoice face.

    Two signals, both needed:

    * the page talks about e-way bills / transportation / address details, and
    * it has no goods table carrying an **amount** column.

    Text alone is not enough -- an invoice face prints "e-Way Bill No." in its
    header box, and an annexure prints "Doc No. : Tax Invoice - 2775" in its
    own. The presence of a priced goods table is what actually distinguishes
    the document that charges money from the one that restates it.
    """
    text = fix_ligatures(page.text or "").lower()
    if not any(marker in text for marker in P.ANNEXURE_MARKERS):
        return False

    table = items_mod.find_table_header(page)
    if table is None:
        return True
    return table.column("amount") is None


def _page_invoice_number(page: PageLayout) -> Optional[str]:
    """Cheap per-page invoice-number probe used only for page grouping."""
    probe = DocumentLayout(pages=[page])
    return header_mod.extract_invoice_number(probe)


def group_pages(doc: DocumentLayout) -> list[list[PageLayout]]:
    """Partition pages into one group per invoice."""
    if doc.page_count <= 1:
        return [list(doc.pages)]

    groups: list[list[PageLayout]] = []
    current_number: Optional[str] = None

    for page in doc.pages:
        if not groups:
            groups.append([page])
            current_number = _page_invoice_number(page)
            continue

        if _is_annexure(page):
            groups[-1].append(page)
            continue

        has_table = items_mod.find_table_header(page) is not None
        number = _page_invoice_number(page)
        starts_new = (
            has_table
            and number is not None
            and current_number is not None
            and number != current_number
        )
        if starts_new:
            groups.append([page])
            current_number = number
        else:
            groups[-1].append(page)
            current_number = current_number or number

    return groups


def _dedupe_items(items: list[LineItem]) -> list[LineItem]:
    """Drop rows repeated across continuation pages.

    Identity is (description, hsn, quantity, amount) -- a genuine invoice may
    legitimately repeat a description, but not with the same quantity *and*
    amount on a continuation page.
    """
    seen: set[tuple] = set()
    out: list[LineItem] = []
    for item in items:
        key = (
            (item.description or "").lower()[:80],
            item.hsn_sac,
            item.quantity,
            item.amount,
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def extract_invoice_from_pages(pages: list[PageLayout]) -> InvoiceDocument:
    """Build one :class:`InvoiceDocument` from the pages that belong to it."""
    sub = DocumentLayout(pages=pages)

    # An e-way-bill annexure restates the same figures under different
    # captions and in a different order ("Tot.Taxable Amt", "Other Amt",
    # "Total Inv Amt"). The invoice face is authoritative, so monetary fields
    # are read from the face only, with the annexure as a fallback for fields
    # the face does not carry at all (distance, transporter, dispatch point).
    face_pages = [page for page in pages if not _is_annexure(page)] or pages
    face = DocumentLayout(pages=face_pages)

    invoice = InvoiceDocument()

    header_mod.apply_header(invoice, sub)
    invoice.seller, invoice.buyer, invoice.consignee = extract_parties(sub)

    # Goods tables live on the invoice face. An annexure's "Goods Details"
    # grid restates the same row without prices and would otherwise be
    # emitted as a second, empty line item.
    collected: list[LineItem] = []
    truck_numbers: list[str] = []
    for page in face_pages:
        table = items_mod.find_table_header(page)
        if table is None:
            continue
        collected.extend(items_mod.extract_line_items(page, table))
        # Some layouts carry the vehicle only inside the goods table, where a
        # stacked "Truck"/"No" header defeats the normal label lookup.
        truck_numbers.extend(items_mod.extract_truck_numbers(page, table))
    invoice.items = _dedupe_items(collected)

    _backfill_item_identity(invoice, face)

    invoice.taxes = extract_taxes(face)
    invoice.totals = extract_totals(face)
    invoice.transport = extract_transport(sub)
    if invoice.transport.vehicle_number is None and truck_numbers:
        invoice.transport.vehicle_number = truck_numbers[0]
    if len(truck_numbers) > 1:
        invoice.additional_fields["all_vehicle_numbers"] = ", ".join(truck_numbers)
    invoice.source_pages = [page.number for page in pages]

    _backfill(invoice)
    return invoice


def _backfill_item_identity(invoice: InvoiceDocument, face: DocumentLayout) -> None:
    """Fill item description / HSN from header fields where the table has none.

    One layout family lists e-way-bill movements in its table (S.No, E-Way
    Bill No., Truck No, Weight, Rate, Amount) and prints the goods identity
    once in the header as "Description : Imported Coal" and
    "HSN Code : 27011920". Copying a value the document printed elsewhere is
    still source data, so this stays on the extraction side of the line --
    unlike arithmetic, which belongs in validation.
    """
    if not invoice.items:
        return
    if any(item.description or item.hsn_sac for item in invoice.items):
        return

    description = label_value(
        face.pages, P.GOODS_DESCRIPTION_LABELS,
        validator=lambda r: squeeze(r.strip(" :")) or None,
        allow_below=False,
    )
    hsn = label_value(
        face.pages, P.HSN_LABELS,
        validator=lambda r: (m.group(1) if (m := P.HSN_RE.search(r)) else None),
    )
    if description and len(description) > 120:
        description = None

    for item in invoice.items:
        item.description = item.description or description
        item.hsn_sac = item.hsn_sac or hsn


def _backfill(invoice: InvoiceDocument) -> None:
    """Fill gaps using values already extracted -- never by arithmetic.

    Copying a figure the document printed elsewhere is still source data; a
    computed figure is not, and belongs in validation output instead.
    """
    totals = invoice.totals
    # Order matters. A single goods row's own amount is a better stand-in for
    # the taxable value than a "Gross Value" subtotal, which in several layouts
    # is printed *after* GST and would overstate the taxable base.
    if totals.taxable_amount is None and len(invoice.items) == 1:
        totals.taxable_amount = invoice.items[0].amount
    if totals.taxable_amount is None and totals.subtotal is not None:
        totals.taxable_amount = totals.subtotal
    if totals.subtotal is None and totals.taxable_amount is not None:
        totals.subtotal = totals.taxable_amount

    # Per-line GST printed only in the goods table (Crystal Reports family).
    for source, target in (
        ("cgst", invoice.taxes.cgst),
        ("sgst", invoice.taxes.sgst),
        ("igst", invoice.taxes.igst),
    ):
        if target.amount is not None:
            continue
        amounts = [
            getattr(item, f"{source}_amount") for item in invoice.items
            if getattr(item, f"{source}_amount") is not None
        ]
        if amounts:
            target.amount = sum(amounts)
        rates = [
            getattr(item, f"{source}_rate") for item in invoice.items
            if getattr(item, f"{source}_rate") is not None
        ]
        if rates and target.rate is None:
            target.rate = rates[0]


def extract(
    data: bytes,
    filename: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> ExtractionResult:
    """Run the full deterministic pipeline over PDF bytes."""
    settings = settings or get_settings()
    started = time.perf_counter()

    doc = load_document(data, filename=filename, settings=settings)

    invoices: list[InvoiceDocument] = []
    warnings: list[str] = []
    for pages in group_pages(doc):
        try:
            invoices.append(extract_invoice_from_pages(pages))
        except Exception as exc:  # noqa: BLE001 - one bad page group is not fatal
            logger.exception("Failed to extract pages %s", [p.number for p in pages])
            warnings.append(
                f"Extraction failed for pages {[p.number for p in pages]}: {exc}"
            )

    issues = []
    for invoice in invoices:
        issues.extend(validate_invoice(invoice))

    if doc.text_source in ("ocr", "mixed"):
        warnings.append(
            "One or more pages were read by OCR; field accuracy is lower than "
            "for pages with a text layer."
        )
    if not invoices:
        warnings.append("No invoice could be reconstructed from this document.")

    meta = ExtractionMeta(
        method="deterministic",
        filename=filename,
        page_count=doc.page_count,
        ocr_pages=doc.ocr_pages,
        text_source=doc.text_source,
        layout_hint=_layout_hint(doc),
        duration_ms=int((time.perf_counter() - started) * 1000),
        warnings=warnings,
    )
    return ExtractionResult(meta=meta, invoices=invoices, validation=issues)


def _layout_hint(doc: DocumentLayout) -> Optional[str]:
    """A coarse, non-binding description of the detected table shape.

    Reported for observability only -- no extraction decision depends on it,
    so a wrong hint cannot cause a wrong field.
    """
    table = items_mod.find_table_header(doc.pages[0]) if doc.pages else None
    if table is None:
        return "no-goods-table-detected"
    keys = sorted({column.key for column in table.columns})
    return "columns:" + ",".join(keys)
