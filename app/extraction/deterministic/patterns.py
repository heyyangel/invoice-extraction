"""Regex library and label vocabulary for rule-based extraction.

Everything here is *generic Indian-invoice vocabulary*, never a value taken
from a specific sample document. Adding support for a new vendor layout should
mean adding a label synonym to one of these tuples, not a new code path.
"""
from __future__ import annotations

import re

# --------------------------------------------------------------------------
# Statutory identifiers -- these have fixed, checkable shapes.
# --------------------------------------------------------------------------
# 2 state digits + 10-char PAN + entity digit + 'Z' + checksum.
GSTIN_RE = re.compile(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]Z[0-9A-Z])\b")
PAN_RE = re.compile(r"\b([A-Z]{5}\d{4}[A-Z])\b")
# E-way bill numbers are exactly 12 digits.
EWAY_RE = re.compile(r"\b(\d{12})\b")
# IRN is a 64-char hex digest; it may be split across lines in the PDF.
IRN_RE = re.compile(r"\b([0-9a-f]{64})\b", re.IGNORECASE)
IRN_FRAGMENT_RE = re.compile(r"[0-9a-f]{20,}", re.IGNORECASE)
ACK_RE = re.compile(r"\b(\d{15})\b")
HSN_RE = re.compile(r"\b(\d{4}|\d{6}|\d{8})\b")
CIN_RE = re.compile(r"\b([ULZ]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6})\b")
EMAIL_RE = re.compile(r"\b([\w.+-]+@[\w-]+\.[\w.-]+)\b")
PHONE_RE = re.compile(r"(?<!\d)((?:\+91[\s-]?)?\d{10}|(?:0\d{2,4}[\s-]?\d{6,8}))(?!\d)")
PIN_RE = re.compile(r"\b(\d{6})\b")

# Indian commercial vehicle registration, with or without separators:
# GJ03BV6630, GJ 12 BV 2576, DL1CAB1234.
VEHICLE_RE = re.compile(
    r"\b([A-Z]{2}[\s-]?\d{1,2}[\s-]?[A-Z]{0,3}[\s-]?\d{3,4})\b"
)
# Two-letter codes of Indian states/UTs, used to reject false vehicle hits.
STATE_RTO_CODES = {
    "AN", "AP", "AR", "AS", "BR", "CG", "CH", "DD", "DL", "DN", "GA", "GJ",
    "HP", "HR", "JH", "JK", "KA", "KL", "LA", "LD", "MH", "ML", "MN", "MP",
    "MZ", "NL", "OD", "OR", "PB", "PY", "RJ", "SK", "TN", "TR", "TS", "UK",
    "UP", "WB",
}

INDIAN_STATES = {
    "andhra pradesh", "arunachal pradesh", "assam", "bihar", "chhattisgarh",
    "goa", "gujarat", "haryana", "himachal pradesh", "jharkhand", "karnataka",
    "kerala", "madhya pradesh", "maharashtra", "manipur", "meghalaya",
    "mizoram", "nagaland", "odisha", "orissa", "punjab", "rajasthan", "sikkim",
    "tamil nadu", "telangana", "tripura", "uttar pradesh", "uttarakhand",
    "west bengal", "delhi", "new delhi", "jammu and kashmir", "ladakh",
    "puducherry", "chandigarh", "andaman and nicobar islands", "lakshadweep",
    "dadra and nagar haveli and daman and diu",
}

# Units of measure seen on goods invoices.
UNIT_RE = re.compile(
    r"\b(MTS?|M\.?T\.?|KGS?|KG|TON(?:NES?)?|PMT|NOS?|PCS?|UNIT|BAG|LTR?|"
    r"QTL|QUINTAL|CBM|SQM|MTR|BOX|DRUM|JAR)\b",
    re.IGNORECASE,
)

# --------------------------------------------------------------------------
# Label vocabulary. Order matters only where one label is a prefix of another.
# `fix_ligatures` is applied before matching, but patterns stay tolerant of the
# dotted-i dropout seen in the Crystal Reports family ("Compensaton").
# --------------------------------------------------------------------------
INVOICE_NUMBER_LABELS = (
    "invoice no", "invoice number", "invoice #", "inv no", "inv. no",
    "bill no", "tax invoice no", "document no", "voucher no",
)
INVOICE_DATE_LABELS = (
    "invoice date", "invoice dt", "bill date", "dated", "date of invoice",
    "inv date", "date",
)
PO_NUMBER_LABELS = (
    "party po no", "purchase order no", "buyer's order no", "buyer order no",
    "buyer' order no", "po no", "p.o. no", "order no", "customer po",
    "po number", "po#",
)
PO_DATE_LABELS = (
    "party po date", "purchase order date", "buyer's order date", "po date",
    "p.o. date", "order date", "po dt",
)

# Anchors must be *section* labels. Deliberately excluded: a bare "from" or
# "party", which collide with "Dispatch From" and "Party PO No" and would
# silently steal the block.
SELLER_ANCHORS = (
    "supplier", "seller", "consignor", "sold by", "supplier details",
    "company's gst no", "companys gst no", "company's gst", "companys gst",
)
BUYER_ANCHORS = (
    "buyer (bill to)", "buyer(bill to)", "bill to party", "buyer to party",
    "details of receiver", "billed to", "bill to", "buyer", "party name",
    "party gst no", "customer", "invoice to", "sold to",
)
# Deliberately NOT an anchor: a bare "to". Punctuation is stripped before
# label matching, so "to," would match the "to" in "Shipped to Party" and
# "From Place ... To Place" and win on block score. Layouts that introduce the
# buyer with "To, <NAME>" are handled by the unanchored-buyer fallback.
CONSIGNEE_ANCHORS = (
    "consignee (ship to)", "consignee(ship to)", "ship to party",
    "shipped to party", "shipped to", "consignee", "ship to", "delivery to",
)

GSTIN_LABELS = ("gstin/uin", "gstin no", "gstin", "gst no", "gst number", "uin")
PAN_LABELS = ("pan/t no", "pan no", "pan")

# Tax-row labels. Matched against a whole visual line, so they must be
# distinctive enough not to collide with free text.
CGST_LABELS = ("cgst", "central tax", "central gst", "c.g.s.t")
SGST_LABELS = ("sgst", "utgst", "state tax", "state/ut tax", "state gst", "s.g.s.t")
IGST_LABELS = ("igst", "integrated tax", "integrated gst", "i.g.s.t")
CESS_LABELS = (
    "compensation cess", "compensaton cess", "comp cess", "comp. cess",
    "cess non.advol", "cess", "gst cess",
)
TCS_LABELS = ("tcs", "tax collected at source", "t.c.s")

TAXABLE_LABELS = (
    "taxable value", "taxable amount", "taxable amt", "tot.taxable amt",
    "total taxable", "assessable value", "basic amount",
)
SUBTOTAL_LABELS = ("sub total", "subtotal", "gross value", "gross amount", "total amount before tax")
ROUNDOFF_LABELS = ("round off", "rounded off", "round-off", "rounding")
GRAND_TOTAL_LABELS = (
    "grand total", "total invoice value", "total invoice amount",
    "total inv amt", "invoice total", "net amount", "net payable",
    "total amount", "bill amount", "amount payable", "total..",
)
WORDS_LABELS = (
    "amount chargeable (in words)", "amount chargeable(in words)",
    "amount in words", "total (in words)", "total in words",
    "rupees in words", "bill amount :", "amount (in words)",
    "in words",
)

VEHICLE_LABELS = (
    "motor vehicle no", "vehicle no", "vehicle number", "truck no",
    "lorry no", "vehicle/truck no", "motor vehicle no./ r r no",
)
EWAY_LABELS = (
    "e-way bill no", "eway bill no", "e way bill no", "e - way bill no",
    "e-waybill no", "eway bill", "e-way bill", "e way no", "ewb no",
)
TRANSPORTER_LABELS = (
    "transporter name", "transporter id", "transporter", "transport",
    "dispatched through", "despatched through", "carrier",
)
LR_LABELS = (
    "bill of lading/lr-rr no", "l r no", "l.r no", "l.r. no", "lr no",
    "lr-rr no", "lr/rr no", "challan no", "gr no",
)
DISPATCH_FROM_LABELS = (
    "dispatch from", "despatch from", "dispatched from", "despatched from",
    "loading place", "from place", "place of loading", "port",
)
DESTINATION_LABELS = (
    "destination to", "destination", "delivery at", "delivered at",
    "to place", "unloading place", "place of delivery",
)
PLACE_OF_SUPPLY_LABELS = ("place of supply", "supply to", "state of supply")

# Some layouts carry the goods description and HSN as *header* fields rather
# than as table columns -- the table there lists e-way-bill movements instead.
GOODS_DESCRIPTION_LABELS = (
    "description of goods", "description", "commodity", "material",
    "product description", "goods",
)
HSN_LABELS = ("hsn code", "hsn/sac", "hsn sac", "hsn", "sac code", "sac")

IRN_LABELS = ("irn no", "irn", "e-invoice irn", "einvoice irn")
ACK_NO_LABELS = ("ack no", "ack. no", "acknowledgement no", "e -invoice ack. no", "e-invoice ack no")
ACK_DATE_LABELS = ("ack date", "ack. date", "ack dt", "e -invoice ack. dt", "e-invoice ack dt")

BANK_NAME_LABELS = ("bank name", "bank")
BANK_ACCOUNT_LABELS = ("bank a/c no", "a/c no", "account no", "bank a/c. no", "a/c. no")
IFSC_LABELS = ("rtgs/ifsc code", "ifsc code", "ifsc", "branch & ifs code", "ifs code")
BRANCH_LABELS = ("branch name", "branch")

# Table header vocabulary -> canonical column key.
COLUMN_SYNONYMS: dict[str, tuple[str, ...]] = {
    "serial": ("sl", "sr", "s no", "sl no", "sr no", "srno", "s.no", "no", "#", "si"),
    "description": (
        "description of goods", "description of good", "particulars",
        "product name", "description", "goods description", "item",
        "product", "name of product", "product name & desc", "of goods",
    ),
    "hsn": ("hsn/sac", "hsn code", "hsn sac", "hsn", "sac", "hsncode"),
    "quantity": ("quantity", "qty", "qty.", "weight", "weight(mt)", "nos"),
    "unit": ("unit", "uom", "per", "units"),
    "rate": ("basic rate", "rate", "price", "rate(pmt)", "unit price", "rate pmt"),
    "amount": ("amount", "amount (rs.)", "amount(rs.)", "value", "taxable value", "amount rs"),
    "cgst": ("cgst",),
    "sgst": ("sgst", "sgst/utgst"),
    "igst": ("igst",),
    "gst_percent": ("gst %", "gst%"),
    "size": ("size", "gcv", "gcv size"),
    "truck": ("truck", "truck no", "vehicle no"),
}

# Lines containing any of these are table footers / tax rows, not goods rows.
NON_ITEM_ROW_MARKERS = (
    "total", "sub total", "subtotal", "cgst", "sgst", "igst", "tcs",
    "cess", "round off", "grand total", "taxable", "output tax",
    "amount chargeable", "in words", "e. & o.e", "e.& o.e", "carried forward",
    "continued", "output compensation",
)

DOC_TITLE_RE = re.compile(
    r"\b(TAX\s+INVOICE|PROFORMA\s+INVOICE|COMMERCIAL\s+INVOICE|CREDIT\s+NOTE|"
    r"DEBIT\s+NOTE|DEBIT\s+MEMO|BILL\s+OF\s+SUPPLY|INVOICE)\b",
    re.IGNORECASE,
)

# Pages that merely annexe an invoice (e-way bill print-outs) -- they repeat
# the invoice number and must NOT become a second invoice.
ANNEXURE_MARKERS = (
    "e-way bill", "eway bill", "e way bill",
    "transportation details", "address details", "vehicle details",
)


def looks_like_vehicle(token: str) -> bool:
    """Reject GSTIN fragments and random alphanumerics that match VEHICLE_RE."""
    compact = re.sub(r"[\s-]", "", token or "").upper()
    if not (8 <= len(compact) <= 11):
        return False
    if not re.fullmatch(r"[A-Z]{2}\d{1,2}[A-Z]{0,3}\d{3,4}", compact):
        return False
    return compact[:2] in STATE_RTO_CODES


# --------------------------------------------------------------------------
# A value that is itself a caption is not a value.
#
# Two-column headers print the *next* field's label where the previous field's
# value would be ("Buyer' Order No | Other References"). Without this check a
# missing PO number silently becomes the string "Other".
# --------------------------------------------------------------------------
# Captions that routinely trail a *value* on the same visual row, because the
# next field's caption shares the row: "Distance 234 KM | Valid Upto 09-Jun-25".
# Deliberately a small, explicit set rather than the whole label vocabulary --
# "Port" is a dispatch caption but is also the last word of "Navlakhi Port",
# and trimming against every known label would eat it.
TRAILING_CAPTIONS: tuple[str, ...] = (
    "valid upto", "valid up to", "valid till",
    "qty", "quantity", "l.r", "l.r no", "lr no", "lr.no", "l.r dt",
    "dt", "dt.", "date", "time of removal", "removal of goods",
    "date & time of removal of goods", "date and time of removal of goods",
    "date & time of supply", "other references", "delivery note",
    "e-way bill no", "state name", "place of supply", "mode/terms of payment",
)

_ALL_LABELS: tuple[str, ...] = tuple({
    label
    for group in (
        INVOICE_NUMBER_LABELS, INVOICE_DATE_LABELS, PO_NUMBER_LABELS,
        PO_DATE_LABELS, SELLER_ANCHORS, BUYER_ANCHORS, CONSIGNEE_ANCHORS,
        GSTIN_LABELS, PAN_LABELS, TAXABLE_LABELS, SUBTOTAL_LABELS,
        ROUNDOFF_LABELS, GRAND_TOTAL_LABELS, WORDS_LABELS, VEHICLE_LABELS,
        EWAY_LABELS, TRANSPORTER_LABELS, LR_LABELS, DISPATCH_FROM_LABELS,
        DESTINATION_LABELS, PLACE_OF_SUPPLY_LABELS, IRN_LABELS,
        ACK_NO_LABELS, ACK_DATE_LABELS, BANK_NAME_LABELS,
        BANK_ACCOUNT_LABELS, IFSC_LABELS, BRANCH_LABELS,
    )
    for label in group
} | {
    # Captions that are not themselves extraction targets but do appear in the
    # value position of a neighbouring field.
    "other references", "delivery note", "delivery note date",
    "dispatch doc no", "despatch document no", "other amt",
    "mode/terms of payment", "per.inv.no", "per inv no", "dt", "date",
    "e-way bill no", "state name", "payment terms", "terms of payment",
} | set(TRAILING_CAPTIONS))


_COMPACT_RE = re.compile(r"[^a-z0-9]+")

_TRAILING_KEYS = frozenset(
    _COMPACT_RE.sub("", c) for c in TRAILING_CAPTIONS
)

# Normalised once at import rather than per call.
_LABEL_KEYS: frozenset[str] = frozenset(
    _COMPACT_RE.sub("", lb.lower()) for lb in _ALL_LABELS
) - {""}
_LABEL_PREFIXES: tuple[str, ...] = tuple(
    sorted({k for k in _LABEL_KEYS if len(k) >= 4})
)


def is_label_text(text: str) -> bool:
    """True when a string is a field caption rather than a field value."""
    key = _COMPACT_RE.sub("", (text or "").lower())
    if not key:
        return True
    return key in _LABEL_KEYS


def trim_trailing_label(text: str) -> str:
    """Drop a caption that trails a value on the same visual row.

    "234 KM Valid Upto" is the distance followed by the *next* field's
    caption. Only an exact caption match is removed, so a value that merely
    ends in a common word is left alone.
    """
    value = (text or "").strip()
    # Repeat: a row can run on through two captions at once, as in
    # "L.R No. NAV0625 Dt." where both "L.R" and "Dt." trail the value.
    for _ in range(3):
        words = value.split()
        trimmed = None
        # Longest tail first, so "Date & Time of Removal Of Goods" beats the
        # shorter "Removal of Goods" and the whole caption goes.
        for take in range(min(7, len(words)), 0, -1):
            if take >= len(words):
                continue
            tail = _COMPACT_RE.sub("", " ".join(words[-take:]).lower())
            if tail in _TRAILING_KEYS:
                trimmed = " ".join(words[:-take]).strip(" :,-")
                break
        if trimmed is None:
            break
        value = trimmed
    return value


def starts_with_label(text: str) -> bool:
    """True when a string *begins* with a caption, e.g. "Other References"."""
    key = _COMPACT_RE.sub("", (text or "").lower())
    if not key:
        return True
    return key.startswith(_LABEL_PREFIXES)


# "For, VASUKI GLOBAL INDUSTRIES LIMITED" above the authorised signature is a
# near-universal convention and a reliable seller-name fallback.
# Searched (not matched) because the phrase often shares a visual row with an
# unrelated left-hand column, e.g. "Company's GST No. ... For, VASUKI ...".
SIGNATURE_FOR_RE = re.compile(
    r"(?:^|\s)for[,:]\s+(?P<name>[A-Z][A-Za-z0-9&.()' -]{6,80}?)\s*$",
    re.IGNORECASE,
)
