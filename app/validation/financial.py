"""Financial cross-checks.

Contract: these functions **report**, they never repair. Every figure in the
JSON is what the document printed; where the arithmetic does not reconcile we
attach a :class:`ValidationIssue` so a consumer can decide what to do. Silently
"fixing" a total would destroy exactly the signal an invoice-ingestion system
needs.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Optional

from app.schemas.invoice import InvoiceDocument, ValidationIssue

# Rupee tolerance. Invoices routinely round each component to two decimals and
# then round the total to the nearest rupee, so sub-rupee drift is expected.
TOLERANCE = Decimal("1.00")
LINE_TOLERANCE = Decimal("1.00")


def _issue(
    check: str,
    message: str,
    expected: Optional[Decimal],
    found: Optional[Decimal],
    severity: str = "warning",
) -> ValidationIssue:
    difference = None
    if expected is not None and found is not None:
        difference = (found - expected).quantize(Decimal("0.01"))
    return ValidationIssue(
        severity=severity, check=check, message=message,
        expected=expected, found=found, difference=difference,
    )


def validate_invoice(invoice: InvoiceDocument) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    issues.extend(_check_line_amounts(invoice))
    issues.extend(_check_taxable_amount(invoice))
    issues.extend(_check_grand_total(invoice))
    issues.extend(_check_gstin_consistency(invoice))
    issues.extend(_check_required_fields(invoice))
    return issues


def _check_line_amounts(invoice: InvoiceDocument) -> list[ValidationIssue]:
    issues = []
    for index, item in enumerate(invoice.items, start=1):
        if item.quantity is None or item.rate is None or item.amount is None:
            continue
        expected = (item.quantity * item.rate).quantize(Decimal("0.01"))
        if abs(expected - item.amount) > LINE_TOLERANCE:
            issues.append(_issue(
                "line_item_amount",
                f"Line {index}: quantity x rate = {expected} but the printed "
                f"amount is {item.amount}.",
                expected, item.amount,
            ))
    return issues


def _check_taxable_amount(invoice: InvoiceDocument) -> list[ValidationIssue]:
    taxable = invoice.totals.taxable_amount
    amounts = [item.amount for item in invoice.items if item.amount is not None]
    if taxable is None or not amounts:
        return []
    expected = sum(amounts)
    if abs(expected - taxable) > TOLERANCE:
        return [_issue(
            "taxable_amount_sum",
            f"Line-item amounts sum to {expected} but the taxable amount is "
            f"{taxable}.",
            Decimal(expected), taxable,
        )]
    return []


def _check_grand_total(invoice: InvoiceDocument) -> list[ValidationIssue]:
    totals, taxes = invoice.totals, invoice.taxes
    if totals.grand_total is None:
        return []

    base = totals.taxable_amount if totals.taxable_amount is not None else totals.subtotal
    if base is None:
        return []

    components = [
        taxes.cgst.amount, taxes.sgst.amount, taxes.igst.amount,
        taxes.compensation_cess.amount, taxes.tcs.amount, totals.round_off,
    ]
    expected = base + sum(c for c in components if c is not None)
    expected = Decimal(expected).quantize(Decimal("0.01"))

    if abs(expected - totals.grand_total) > TOLERANCE:
        return [_issue(
            "grand_total_sum",
            "Taxable amount plus CGST, SGST, IGST, cess, TCS and round-off = "
            f"{expected}, but the printed grand total is {totals.grand_total}. "
            "Both values are reported as extracted; neither was altered.",
            expected, totals.grand_total,
        )]
    return []


def _check_gstin_consistency(invoice: InvoiceDocument) -> list[ValidationIssue]:
    """A GSTIN embeds the PAN at positions 3-12 and the state code at 1-2."""
    issues = []
    for role, party in (("seller", invoice.seller), ("buyer", invoice.buyer)):
        if not party or not party.gstin:
            continue
        gstin = party.gstin
        if party.pan and gstin[2:12] != party.pan:
            issues.append(_issue(
                "gstin_pan_mismatch",
                f"The {role} GSTIN {gstin} embeds PAN {gstin[2:12]}, but the "
                f"extracted PAN is {party.pan}.",
                None, None, severity="warning",
            ))
        if party.state_code and gstin[:2] != party.state_code.zfill(2):
            issues.append(_issue(
                "gstin_state_mismatch",
                f"The {role} GSTIN {gstin} is registered in state "
                f"{gstin[:2]}, but the extracted state code is "
                f"{party.state_code}.",
                None, None, severity="info",
            ))
    if (
        invoice.seller.gstin and invoice.buyer.gstin
        and invoice.seller.gstin == invoice.buyer.gstin
    ):
        issues.append(_issue(
            "same_gstin",
            "Seller and buyer resolved to the same GSTIN; one of the two "
            "party blocks was probably misattributed.",
            None, None, severity="error",
        ))
    return issues


# Fields whose absence usually means the layout was not understood, rather
# than that the invoice genuinely lacks them.
_REQUIRED = (
    ("invoice.number", lambda i: i.invoice.number),
    ("invoice.date", lambda i: i.invoice.date),
    ("seller_gstin", lambda i: i.seller.gstin),
    ("buyer_gstin", lambda i: i.buyer.gstin),
    ("grand_total", lambda i: i.totals.grand_total),
    ("items", lambda i: i.items or None),
)


def _check_required_fields(invoice: InvoiceDocument) -> list[ValidationIssue]:
    missing = [name for name, getter in _REQUIRED if getter(invoice) is None]
    if not missing:
        return []
    return [_issue(
        "missing_fields",
        "Returned as null because they could not be located: "
        + ", ".join(missing) + ".",
        None, None, severity="info",
    )]
