"""Transport, e-way bill and logistics fields."""
from __future__ import annotations

import re
from typing import Optional

from app.extraction.deterministic import patterns as P
from app.extraction.deterministic.locator import label_value
from app.extraction.deterministic.parties import _COMPANY_SUFFIX
from app.normalize.dates import find_date, to_iso
from app.normalize.text import squeeze
from app.pdf.layout import DocumentLayout
from app.schemas.invoice import Transport

_PLACEHOLDER = {"na", "n/a", "nil", "none", "-", "--", ":", ""}


# A value never begins with a connective -- "of Supply" is the tail of the
# neighbouring caption "Place of Supply", not a destination.
_FRAGMENT_RE = re.compile(r"^(?:of|to|and|or|no|dt)\b|^&", re.IGNORECASE)


def _plain(raw: str) -> Optional[str]:
    value = squeeze(raw)
    if not value:
        return None
    if _FRAGMENT_RE.match(value):
        return None
    value = P.trim_trailing_label(value).strip(" :,-")
    if not value or value.lower() in _PLACEHOLDER:
        return None
    return value if len(value) <= 120 else value[:120]


def _place(raw: str) -> Optional[str]:
    """A dispatch point or destination is a place, never a company.

    On boxed layouts the caption's column runs into the consignee block, and
    without this guard "Destination" picks up the tail of the buyer's name.
    """
    value = _plain(raw)
    if value and _COMPANY_SUFFIX.search(value):
        return None
    return value


def _vehicle_validator(raw: str) -> Optional[str]:
    text = (raw or "").upper()
    for match in P.VEHICLE_RE.finditer(text):
        token = match.group(1)
        if P.looks_like_vehicle(token):
            return re.sub(r"[\s-]", "", token)
    return None


def _eway_validator(raw: str) -> Optional[str]:
    match = P.EWAY_RE.search(raw or "")
    return match.group(1) if match else None


def extract_transport(doc: DocumentLayout) -> Transport:
    transport = Transport()

    transport.vehicle_number = label_value(
        doc.pages, P.VEHICLE_LABELS, validator=_vehicle_validator
    )
    transport.eway_bill_number = label_value(
        doc.pages, P.EWAY_LABELS, validator=_eway_validator
    )
    transport.transporter_name = label_value(
        doc.pages, P.TRANSPORTER_LABELS, validator=_plain
    )
    # An LR / GR / challan number is an identifier, so it must carry a digit.
    # Without that guard a neighbouring consignee name to the left of the
    # caption is accepted as the number.
    transport.lr_rr_number = label_value(
        doc.pages, P.LR_LABELS,
        validator=lambda r: (v if (v := _plain(r)) and any(c.isdigit() for c in v) else None),
    )
    transport.dispatched_from = label_value(
        doc.pages, P.DISPATCH_FROM_LABELS, validator=_place
    )
    transport.destination = label_value(
        doc.pages, P.DESTINATION_LABELS, validator=_place
    )
    transport.dispatched_through = label_value(
        doc.pages, ("dispatched through", "despatched through"), validator=_plain
    )
    transport.distance = label_value(
        doc.pages, ("approx distance", "approx. distance", "distance"), validator=_plain
    )

    # E-way bill date is printed under its own label on annexure pages, and
    # otherwise alongside the number.
    raw_date = label_value(
        doc.pages,
        ("e-way bill date", "eway bill date", "e way bill date", "generated date"),
        validator=lambda r: find_date(r),
    )
    if raw_date:
        transport.eway_bill_date = to_iso(raw_date)

    # Last resort for the vehicle: the "GJ03BZ6663 dt. 1-Jun-25" reference line
    # or a bare registration anywhere in the transport area of the document.
    if not transport.vehicle_number:
        transport.vehicle_number = _scan_vehicle(doc)

    return transport


def _scan_vehicle(doc: DocumentLayout) -> Optional[str]:
    """Find a registration number near any transport-ish label."""
    hints = ("vehicle", "truck", "lorry", "reference no", "dispatch", "despatch")
    for line in doc.lines:
        low = (squeeze(line.text) or "").lower()
        if not any(hint in low for hint in hints):
            continue
        found = _vehicle_validator(line.text)
        if found:
            return found
    return None
