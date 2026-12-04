"""Invoice-level header fields: number, dates, PO, e-invoice, bank, place of supply."""
from __future__ import annotations

import re
from typing import Optional

from app.extraction.deterministic import patterns as P
from app.extraction.deterministic.locator import (
    find_label, label_value, value_below, value_right_of,
)
from app.normalize.dates import find_date, normalize_date_field, to_iso
from app.normalize.text import fix_ligatures, squeeze
from app.pdf.layout import DocumentLayout
from app.schemas.invoice import (
    BankDetails, EInvoice, InvoiceDocument, Payment, PurchaseOrder,
)

# An invoice number is alphanumeric with / - _ separators and at least one
# digit. This rejects the labels and stray words a loose match would catch.
_INVOICE_NO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/\-_.]{1,34}$")
_REJECT_AS_NUMBER = {
    "date", "dated", "no", "number", "na", "n/a", "nil", "none", "-", "verbal",
}


def _invoice_number_validator(raw: str) -> Optional[str]:
    token = squeeze(raw) or ""
    # Take the first whitespace-separated token: the rest belongs to the next
    # column ("GT/12399  Date : 01/12/2025" when truncation could not help).
    token = token.split()[0] if token.split() else ""
    token = token.strip(" :,;")
    if not token or token.lower() in _REJECT_AS_NUMBER:
        return None
    if not _INVOICE_NO_RE.match(token) or not re.search(r"\d", token):
        return None
    # A bare date is never an invoice number.
    if find_date(token) == token:
        return None
    return token


def _date_validator(raw: str) -> Optional[str]:
    found = find_date(raw)
    return found if found and to_iso(found) else None


def extract_invoice_number(doc: DocumentLayout) -> Optional[str]:
    return label_value(doc.pages, P.INVOICE_NUMBER_LABELS,
                       validator=_invoice_number_validator)


def extract_invoice_date(doc: DocumentLayout) -> tuple[Optional[str], Optional[str]]:
    """``(iso, raw)``. "Dated"/"Date" are tried only after specific labels."""
    specific = [l for l in P.INVOICE_DATE_LABELS if l != "date"]
    raw = label_value(doc.pages, specific, validator=_date_validator)
    if not raw:
        raw = label_value(doc.pages, ("date",), validator=_date_validator)
    if not raw:
        return None, None
    return to_iso(raw), raw


def extract_purchase_order(doc: DocumentLayout) -> PurchaseOrder:
    po = PurchaseOrder()
    number = label_value(doc.pages, P.PO_NUMBER_LABELS, validator=_po_validator)
    po.number = number
    raw_date = label_value(doc.pages, P.PO_DATE_LABELS, validator=_date_validator)
    if raw_date:
        po.date, po.date_raw = to_iso(raw_date), raw_date
    return po


def _po_validator(raw: str) -> Optional[str]:
    text = squeeze(raw)
    if not text:
        return None
    words = text.split()
    # A multi-word, digit-free string is prose, not an order reference. One
    # sample form prints the buyer's name in its "Buyer's Order No" box; the
    # honest answer there is null, not a company name.
    if len(words) > 2 and not re.search(r"\d", text):
        return None
    token = words[0].strip(" :,;")
    if not token or token.lower() in {"dt", "dt.", "date", "-", ":"}:
        return None
    # "VERBAL" is a real, meaningful PO value on these invoices.
    if len(token) > 40:
        return None
    return token


def extract_place_of_supply(doc: DocumentLayout) -> Optional[str]:
    value = label_value(doc.pages, P.PLACE_OF_SUPPLY_LABELS)
    if not value:
        return None
    value = re.sub(r"^\d{1,2}\s*[-:]\s*", "", value).strip(" :,-")
    return squeeze(value)


def extract_document_title(doc: DocumentLayout) -> tuple[Optional[str], Optional[str]]:
    """``(document_title, invoice_type)`` from the banner line on page 1."""
    for line in doc.pages[0].lines[:40]:
        text = squeeze(fix_ligatures(line.text)) or ""
        match = P.DOC_TITLE_RE.search(text)
        if match:
            return text, match.group(1).upper().replace("  ", " ")
    return None, None


def extract_e_invoice(doc: DocumentLayout) -> EInvoice:
    """IRN / Ack details.

    IRNs are routinely wrapped across two lines, so when the labelled value is
    a short hex fragment we stitch it to the following fragment and accept the
    result only if it is a full 64-char digest.
    """
    info = EInvoice()

    for hit in find_label(doc.pages, P.IRN_LABELS):
        candidate = value_right_of(hit) or value_below(hit) or ""
        joined = re.sub(r"[^0-9a-fA-F]", "", candidate)
        if len(joined) < 64:
            following = hit.page.lines_below(hit.mid_y, limit=3)
            for line in following:
                joined += re.sub(r"[^0-9a-fA-F]", "", line.text)
                if len(joined) >= 64:
                    break
        match = P.IRN_RE.search(joined)
        if match:
            info.irn = match.group(1).lower()
            break

    ack = label_value(doc.pages, P.ACK_NO_LABELS,
                      validator=lambda r: (m.group(1) if (m := P.ACK_RE.search(r)) else None))
    info.ack_number = ack
    ack_date = label_value(doc.pages, P.ACK_DATE_LABELS, validator=_date_validator)
    if ack_date:
        info.ack_date = to_iso(ack_date)
    return info


def extract_bank_details(doc: DocumentLayout) -> BankDetails:
    bank = BankDetails()
    bank.bank_name = label_value(doc.pages, P.BANK_NAME_LABELS,
                                 validator=lambda r: squeeze(r.strip(" :")) or None)
    bank.account_number = label_value(
        doc.pages, P.BANK_ACCOUNT_LABELS,
        validator=lambda r: (m.group() if (m := re.search(r"\d{8,20}", r)) else None),
    )
    bank.ifsc = label_value(
        doc.pages, P.IFSC_LABELS,
        validator=lambda r: (m.group() if (m := re.search(r"\b[A-Z]{4}0[A-Z0-9]{6}\b", r.upper())) else None),
    )
    bank.branch = label_value(doc.pages, P.BRANCH_LABELS,
                              validator=lambda r: squeeze(r.strip(" :")) or None)
    # "Bank Name : HDFC BANK A/C NO.-99953000000006" bundles two fields.
    if bank.bank_name and len(bank.bank_name) > 60:
        bank.bank_name = squeeze(bank.bank_name[:60])
    return bank


def extract_reverse_charge(doc: DocumentLayout) -> Optional[bool]:
    value = label_value(doc.pages, ("reverse charges", "reverse charge"))
    if not value:
        return None
    token = value.strip(" :").lower()
    if token.startswith(("y", "yes", "true")):
        return True
    if token.startswith(("n", "no", "false")):
        return False
    return None


# Header fields that are layout-specific but still worth keeping. Each entry is
# ``canonical_key -> label synonyms``; anything resolved lands in
# ``Invoice.additional_fields`` rather than bloating the core schema.
EXTRA_FIELD_LABELS: dict[str, tuple[str, ...]] = {
    "challan_no": ("challan no",),
    "vessel": ("vessel",),
    "quality": ("quality",),
    "so_number": ("so no", "sales order no"),
    "job_order_no": ("job order no",),
    "basic_rate": ("basic rate rs", "basic rate"),
    "approx_distance": ("approx distance", "approx. distance"),
    "cin": ("cin no", "cin"),
    "udyam": ("udyam no",),
    "delivery_note": ("delivery note",),
    "entry_no": ("entry no",),
    "gcv_size": ("gcv size",),
}


def extract_additional_fields(doc: DocumentLayout) -> dict[str, str]:
    found: dict[str, str] = {}
    for key, labels in EXTRA_FIELD_LABELS.items():
        value = label_value(doc.pages, labels,
                            validator=lambda r: squeeze(r.strip(" :")) or None)
        if value and len(value) <= 80:
            found[key] = value
    return found


PAYMENT_TERMS_LABELS = (
    "payment terms", "mode/terms of payment", "terms of payment",
    "mode of payment",
)
PAYMENT_DUE_LABELS = ("payment due date", "due date", "due on")


def extract_payment(doc: DocumentLayout) -> Payment:
    payment = Payment()
    payment.terms = label_value(
        doc.pages, PAYMENT_TERMS_LABELS,
        validator=lambda r: squeeze(r.strip(" :")) or None,
    )
    raw_due = label_value(doc.pages, PAYMENT_DUE_LABELS, validator=_date_validator)
    if raw_due:
        payment.due_date, payment.due_date_raw = to_iso(raw_due), raw_due
    return payment


def apply_header(document: InvoiceDocument, doc: DocumentLayout) -> None:
    """Populate every header-level field on ``document`` in place."""
    info = document.invoice
    info.number = extract_invoice_number(doc)
    info.date, info.date_raw = extract_invoice_date(doc)
    info.document_title, info.document_type = extract_document_title(doc)
    info.place_of_supply = extract_place_of_supply(doc)
    info.reverse_charge = extract_reverse_charge(doc)
    info.purchase_order = extract_purchase_order(doc)

    document.einvoice = extract_e_invoice(doc)
    document.bank_details = extract_bank_details(doc)
    document.payment = extract_payment(doc)
    document.additional_fields.update(extract_additional_fields(doc))
