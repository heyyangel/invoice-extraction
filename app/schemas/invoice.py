"""Canonical invoice schema shared by BOTH extraction pipelines.

Design notes
------------
* Every business field is Optional and defaults to ``None``. "Not found" and
  "found but empty" both collapse to ``null`` -- we never invent a value.
* Monetary / quantity fields are ``Decimal`` so that Indian-format strings
  ("2,01,600.00") survive normalisation without float drift.
* ``raw`` sidecar fields keep the original on-document string where the
  normalised form could lose information (dates especially).
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class Base(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")


class Party(Base):
    """A seller / buyer / consignee block."""

    name: Optional[str] = None
    address: Optional[str] = None
    gstin: Optional[str] = None
    pan: Optional[str] = None
    state: Optional[str] = None
    state_code: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None


class LineItem(Base):
    serial_number: Optional[int] = None
    description: Optional[str] = None
    hsn_sac: Optional[str] = None
    quantity: Optional[Decimal] = None
    unit: Optional[str] = None
    rate: Optional[Decimal] = None
    amount: Optional[Decimal] = None
    # Per-line taxes are present in some layouts (Crystal Reports family).
    cgst_rate: Optional[Decimal] = None
    cgst_amount: Optional[Decimal] = None
    sgst_rate: Optional[Decimal] = None
    sgst_amount: Optional[Decimal] = None
    igst_rate: Optional[Decimal] = None
    igst_amount: Optional[Decimal] = None


class TaxComponent(Base):
    rate: Optional[Decimal] = None
    amount: Optional[Decimal] = None


class Taxes(Base):
    cgst: TaxComponent = Field(default_factory=TaxComponent)
    sgst: TaxComponent = Field(default_factory=TaxComponent)
    igst: TaxComponent = Field(default_factory=TaxComponent)
    compensation_cess: TaxComponent = Field(default_factory=TaxComponent)
    tcs: TaxComponent = Field(default_factory=TaxComponent)
    total_tax: Optional[Decimal] = None


class Totals(Base):
    taxable_amount: Optional[Decimal] = None
    subtotal: Optional[Decimal] = None
    round_off: Optional[Decimal] = None
    grand_total: Optional[Decimal] = None
    amount_in_words: Optional[str] = None
    currency: Optional[str] = "INR"


class Transport(Base):
    vehicle_number: Optional[str] = None
    eway_bill_number: Optional[str] = None
    eway_bill_date: Optional[str] = None
    transporter_name: Optional[str] = None
    lr_rr_number: Optional[str] = None
    dispatched_from: Optional[str] = None
    destination: Optional[str] = None
    dispatched_through: Optional[str] = None
    distance: Optional[str] = None


class PurchaseOrder(Base):
    number: Optional[str] = None
    date: Optional[str] = None
    raw_date: Optional[str] = None


class BankDetails(Base):
    bank_name: Optional[str] = None
    account_number: Optional[str] = None
    ifsc: Optional[str] = None
    branch: Optional[str] = None


class EInvoice(Base):
    irn: Optional[str] = None
    ack_number: Optional[str] = None
    ack_date: Optional[str] = None


class Invoice(Base):
    """One invoice. A multi-page PDF of a single invoice yields exactly one."""

    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None          # ISO-8601 (YYYY-MM-DD)
    raw_invoice_date: Optional[str] = None      # exactly as printed
    invoice_type: Optional[str] = None          # "TAX INVOICE", "DEBIT MEMO", ...
    document_title: Optional[str] = None
    place_of_supply: Optional[str] = None
    reverse_charge: Optional[bool] = None

    seller: Party = Field(default_factory=Party)
    buyer: Party = Field(default_factory=Party)
    consignee: Optional[Party] = None

    purchase_order: PurchaseOrder = Field(default_factory=PurchaseOrder)
    line_items: list[LineItem] = Field(default_factory=list)
    taxes: Taxes = Field(default_factory=Taxes)
    totals: Totals = Field(default_factory=Totals)
    transport: Transport = Field(default_factory=Transport)
    bank_details: BankDetails = Field(default_factory=BankDetails)
    e_invoice: EInvoice = Field(default_factory=EInvoice)

    # Anything layout-specific worth keeping but not worth a first-class field
    # (challan no, vessel, quality, job order no, payment terms, ...).
    additional_fields: dict[str, Any] = Field(default_factory=dict)

    source_pages: list[int] = Field(default_factory=list)


class ValidationIssue(Base):
    """A financial cross-check that did not reconcile.

    Issues are *reported*, never auto-corrected: extracted source values are
    left exactly as they appeared on the document.
    """

    severity: Literal["error", "warning", "info"] = "warning"
    check: str
    message: str
    expected: Optional[Decimal] = None
    found: Optional[Decimal] = None
    difference: Optional[Decimal] = None


class ExtractionMeta(Base):
    method: Literal["deterministic", "llm"]
    filename: Optional[str] = None
    page_count: int = 0
    scanned_pages: list[int] = Field(default_factory=list)
    text_source: Literal["text_layer", "ocr", "mixed", "none"] = "none"
    layout_hint: Optional[str] = None
    duration_ms: Optional[int] = None
    model: Optional[str] = None
    warnings: list[str] = Field(default_factory=list)


class ExtractionResult(Base):
    """Top-level API response. Identical shape for both pipelines."""

    meta: ExtractionMeta
    invoices: list[Invoice] = Field(default_factory=list)
    validation: list[ValidationIssue] = Field(default_factory=list)


class ErrorResponse(Base):
    code: str
    message: str
    detail: Any = None
