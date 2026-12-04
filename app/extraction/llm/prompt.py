"""Prompt and response schema for the LLM pipeline.

The schema handed to the model is derived from the *same* Pydantic models the
deterministic flow produces, so the two pipelines cannot drift apart. Gemini's
structured-output mode accepts a restricted subset of JSON Schema, so we
translate rather than pass Pydantic's output through verbatim.
"""
from __future__ import annotations

SYSTEM_INSTRUCTION = """\
You are an invoice data extraction engine for Indian GST tax invoices.

You will receive a PDF. Read the document itself -- including scanned pages,
stamps and tables -- and return structured data.

Rules you must follow exactly:

1. Return ONLY data that is actually printed in the document. If a field is
   absent, unreadable, or you are not confident, return null. Never guess,
   never infer, never carry a value over from a similar invoice.
2. Do not compute values. If the document does not print a subtotal, return
   null for it -- do not add up the lines yourself. Arithmetic checking is
   done downstream.
3. Copy numbers as digits without grouping separators or currency symbols:
   "2,01,600.00" becomes 201600.00. Keep the sign: a round-off printed as
   (0.18) or -0.18 is -0.18.
4. Dates: return ISO-8601 (YYYY-MM-DD) in the date field and the exact printed
   string in the matching raw_* field. Indian invoices are day-first, so
   "03/12/2025" is 2025-12-03.
5. Seller is the party ISSUING the invoice (the letterhead / "Supplier" /
   "Consignor" / the GSTIN under "Company's GST No."). Buyer is the party
   BILLED ("Bill To" / "Buyer" / "Details of Receiver"). The consignee
   ("Ship To") may be the same as the buyer or different -- report it as
   printed. Do not swap these.
6. One invoice per invoice document. If the PDF contains annexure pages such
   as an e-way bill print-out for the same invoice number, fold them into the
   SAME invoice object -- do not emit a duplicate. Only emit more than one
   invoice if the PDF genuinely contains more than one distinct invoice number.
7. Line items are goods/services rows only. Tax rows printed inside the goods
   table (OUTPUT CGST, CESS, TCS) are taxes, not line items.
8. GSTIN is 15 characters: 2 digits, 5 letters, 4 digits, 1 letter, 1
   alphanumeric, 'Z', 1 alphanumeric. Vehicle numbers look like GJ03BV6630.
   E-way bill numbers are 12 digits.
9. Put any other useful labelled field that has no dedicated slot into
   additional_fields as a flat string-to-string map (for example challan_no,
   vessel, quality, payment_terms, approx_distance).
"""

USER_PROMPT = """\
Extract all invoice information from the attached PDF into the provided JSON
schema. Use null for anything not present or not legible. Do not fabricate.
"""


def _obj(properties: dict, required: list[str] | None = None) -> dict:
    schema = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return schema


_STR = {"type": "string", "nullable": True}
_NUM = {"type": "number", "nullable": True}
_BOOL = {"type": "boolean", "nullable": True}

_PARTY = _obj({
    "name": _STR, "address": _STR, "gstin": _STR, "pan": _STR,
    "state": _STR, "state_code": _STR, "email": _STR, "phone": _STR,
})

_TAX_COMPONENT = _obj({"rate": _NUM, "amount": _NUM})

_LINE_ITEM = _obj({
    "serial_number": {"type": "integer", "nullable": True},
    "description": _STR, "hsn_sac": _STR,
    "quantity": _NUM, "unit": _STR, "rate": _NUM, "amount": _NUM,
    "cgst_rate": _NUM, "cgst_amount": _NUM,
    "sgst_rate": _NUM, "sgst_amount": _NUM,
    "igst_rate": _NUM, "igst_amount": _NUM,
})

_INVOICE = _obj({
    "invoice_number": _STR,
    "invoice_date": _STR,
    "raw_invoice_date": _STR,
    "invoice_type": _STR,
    "document_title": _STR,
    "place_of_supply": _STR,
    "reverse_charge": _BOOL,
    "seller": _PARTY,
    "buyer": _PARTY,
    "consignee": _PARTY,
    "purchase_order": _obj({"number": _STR, "date": _STR, "raw_date": _STR}),
    "line_items": {"type": "array", "items": _LINE_ITEM},
    "taxes": _obj({
        "cgst": _TAX_COMPONENT, "sgst": _TAX_COMPONENT, "igst": _TAX_COMPONENT,
        "compensation_cess": _TAX_COMPONENT, "tcs": _TAX_COMPONENT,
        "total_tax": _NUM,
    }),
    "totals": _obj({
        "taxable_amount": _NUM, "subtotal": _NUM, "round_off": _NUM,
        "grand_total": _NUM, "amount_in_words": _STR, "currency": _STR,
    }),
    "transport": _obj({
        "vehicle_number": _STR, "eway_bill_number": _STR, "eway_bill_date": _STR,
        "transporter_name": _STR, "lr_rr_number": _STR, "dispatched_from": _STR,
        "destination": _STR, "dispatched_through": _STR, "distance": _STR,
    }),
    "bank_details": _obj({
        "bank_name": _STR, "account_number": _STR, "ifsc": _STR, "branch": _STR,
    }),
    "e_invoice": _obj({"irn": _STR, "ack_number": _STR, "ack_date": _STR}),
    "additional_fields": {
        "type": "object",
        "description": "Flat map of any other labelled field found.",
        "properties": {},
    },
    "source_pages": {"type": "array", "items": {"type": "integer"}},
}, required=["invoice_number", "seller", "buyer", "line_items", "totals"])

RESPONSE_SCHEMA = _obj(
    {"invoices": {"type": "array", "items": _INVOICE}},
    required=["invoices"],
)
