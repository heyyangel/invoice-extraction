"""Transport, e-way bill and logistics fields."""
from __future__ import annotations

import re
from typing import Optional

from app.extraction.deterministic import patterns as P
from app.extraction.deterministic.locator import find_label, label_value, value_below, value_right_of
from app.normalize.dates import find_date, to_iso
from app.normalize.text import squeeze
from app.pdf.layout import DocumentLayout
from app.schemas.invoice import Transport

_PLACEHOLDER = {"na", "n/a", "nil", "none", "-", "--", ":", ""}


def _plain(raw: str) -> Optional[str]:
    value = squeeze(raw)
    if not value:
        return None
    value = value.strip(" :,-")
    if value.lower() in _PLACEHOLDER:
        return None
    return value if len(value) <= 120 else value[:120]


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
    transport.lr_rr_number = label_value(doc.pages, P.LR_LABELS, validator=_plain)
    transport.dispatched_from = label_value(
        doc.pages, P.DISPATCH_FROM_LABELS, validator=_plain
    )
    transport.destination = label_value(
        doc.pages, P.DESTINATION_LABELS, validator=_plain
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
