"""Centralised invoice schema.

This module is the contract. The deterministic pipeline emits exactly this
shape, and an independent LLM pipeline is expected to emit the same shape, so
the two outputs can be diffed field by field.

Conventions
-----------
* Every business field is Optional and defaults to ``None``. "Not present on
  the document" and "present but unreadable" both serialise to ``null``; a
  value is never guessed to fill a gap. ``0.00`` therefore means the document
  printed a zero, which is different information from ``null``.
* Money and quantities are ``Decimal``, so Indian-formatted strings
  ("2,01,600.00") survive normalisation without binary-float drift.
* Dates are ISO-8601 strings, with the exact printed text kept alongside in a
  ``*_raw`` field.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class Base(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")


# --------------------------------------------------------------------------
# invoice
# --------------------------------------------------------------------------
class PurchaseOrder(Base):
    number: Optional[str] = None
    date: Optional[str] = None
    date_raw: Optional[str] = None


class InvoiceInfo(Base):
    number: Optional[str] = None
    date: Optional[str] = None            # ISO-8601 (YYYY-MM-DD)
    date_raw: Optional[str] = None        # exactly as printed
    currency: Optional[str] = "INR"
    document_type: Optional[str] = None   # "TAX INVOICE", "DEBIT MEMO", ...
    document_title: Optional[str] = None
    place_of_supply: Optional[str] = None
    reverse_charge: Optional[bool] = None
    purchase_order: PurchaseOrder = Field(default_factory=PurchaseOrder)


# --------------------------------------------------------------------------
# seller / buyer / consignee
# --------------------------------------------------------------------------
class Party(Base):
    name: Optional[str] = None
    address: Optional[str] = None
    gstin: Optional[str] = None
    pan: Optional[str] = None
    state: Optional[str] = None
    state_code: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None


# --------------------------------------------------------------------------
# items
# --------------------------------------------------------------------------
class LineItem(Base):
    serial_number: Optional[int] = None
    description: Optional[str] = None
    hsn_sac: Optional[str] = None
    quantity: Optional[Decimal] = None
    unit: Optional[str] = None
    rate: Optional[Decimal] = None
    amount: Optional[Decimal] = None
    # Some layouts print GST per line rather than only in the totals block.
    cgst_rate: Optional[Decimal] = None
    cgst_amount: Optional[Decimal] = None
    sgst_rate: Optional[Decimal] = None
    sgst_amount: Optional[Decimal] = None
    igst_rate: Optional[Decimal] = None
    igst_amount: Optional[Decimal] = None


# --------------------------------------------------------------------------
# taxes / totals
# --------------------------------------------------------------------------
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
    subtotal: Optional[Decimal] = None
    taxable_amount: Optional[Decimal] = None
    round_off: Optional[Decimal] = None
    grand_total: Optional[Decimal] = None
    amount_in_words: Optional[str] = None


# --------------------------------------------------------------------------
# transport / einvoice / payment / bank_details
# --------------------------------------------------------------------------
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


class EInvoice(Base):
    irn: Optional[str] = None
    ack_number: Optional[str] = None
    ack_date: Optional[str] = None


class Payment(Base):
    terms: Optional[str] = None
    due_date: Optional[str] = None
    due_date_raw: Optional[str] = None


class BankDetails(Base):
    bank_name: Optional[str] = None
    account_number: Optional[str] = None
    ifsc: Optional[str] = None
    branch: Optional[str] = None


# --------------------------------------------------------------------------
# the invoice document
# --------------------------------------------------------------------------
class InvoiceDocument(Base):
    """One invoice. A multi-page PDF of a single invoice yields exactly one."""

    invoice: InvoiceInfo = Field(default_factory=InvoiceInfo)
    seller: Party = Field(default_factory=Party)
    buyer: Party = Field(default_factory=Party)
    consignee: Optional[Party] = None
    items: list[LineItem] = Field(default_factory=list)
    taxes: Taxes = Field(default_factory=Taxes)
    totals: Totals = Field(default_factory=Totals)
    transport: Transport = Field(default_factory=Transport)
    einvoice: EInvoice = Field(default_factory=EInvoice)
    payment: Payment = Field(default_factory=Payment)
    bank_details: BankDetails = Field(default_factory=BankDetails)

    # Labelled fields that are real but too layout-specific to deserve a slot
    # of their own (challan no, vessel, quality, job order no, ...).
    additional_fields: dict[str, Any] = Field(default_factory=dict)
    source_pages: list[int] = Field(default_factory=list)


# --------------------------------------------------------------------------
# response envelope
# --------------------------------------------------------------------------
class ValidationIssue(Base):
    """A financial or consistency check that did not reconcile.

    Issues are *reported*, never applied: the extracted figures are left
    exactly as the document printed them.
    """

    severity: Literal["error", "warning", "info"] = "warning"
    check: str
    message: str
    expected: Optional[Decimal] = None
    found: Optional[Decimal] = None
    difference: Optional[Decimal] = None


class ExtractionMeta(Base):
    method: Literal["deterministic"] = "deterministic"
    filename: Optional[str] = None
    page_count: int = 0
    ocr_pages: list[int] = Field(default_factory=list)
    text_source: Literal["text_layer", "ocr", "mixed", "none"] = "none"
    layout_hint: Optional[str] = None
    duration_ms: Optional[int] = None
    warnings: list[str] = Field(default_factory=list)


class ExtractionResult(Base):
    meta: ExtractionMeta
    invoices: list[InvoiceDocument] = Field(default_factory=list)
    validation: list[ValidationIssue] = Field(default_factory=list)


class ErrorResponse(Base):
    code: str
    message: str
    detail: Any = None
