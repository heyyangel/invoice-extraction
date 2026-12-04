"""Flow 2 orchestration: PDF -> LLM -> validated shared schema.

The model's output is never trusted as-is. It goes through the same
normalisation helpers as Flow 1 (Indian number formats, date parsing, GSTIN
and vehicle shape checks) and then through the same financial validator, so
both pipelines are held to an identical standard and produce an identical
response shape.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any, Optional

import pymupdf
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.errors import LLMNotConfiguredError, LLMResponseError
from app.extraction.deterministic import patterns as P
from app.extraction.llm.client import LLMTransport, build_transport, call_with_retries
from app.extraction.llm.prompt import RESPONSE_SCHEMA, SYSTEM_INSTRUCTION, USER_PROMPT
from app.normalize.dates import to_iso
from app.normalize.numbers import parse_decimal
from app.normalize.text import squeeze
from app.pdf.loader import validate_pdf_bytes
from app.schemas.invoice import ExtractionMeta, ExtractionResult, Invoice
from app.validation.financial import validate_invoice

logger = logging.getLogger(__name__)

_DECIMAL_FIELDS = {
    "quantity", "rate", "amount", "cgst_rate", "cgst_amount", "sgst_rate",
    "sgst_amount", "igst_rate", "igst_amount", "taxable_amount", "subtotal",
    "round_off", "grand_total", "total_tax",
}
_DATE_FIELDS = {"invoice_date", "date", "ack_date", "eway_bill_date"}


def extract(
    data: bytes,
    filename: Optional[str] = None,
    settings: Optional[Settings] = None,
    transport: Optional[LLMTransport] = None,
) -> ExtractionResult:
    """Run the LLM pipeline over PDF bytes.

    ``transport`` is injectable so this function can be exercised end to end
    without credentials or network access.
    """
    settings = settings or get_settings()
    started = time.perf_counter()

    validate_pdf_bytes(data, settings)
    page_count = _page_count(data)
    if page_count > settings.max_pages:
        from app.errors import PayloadTooLargeError

        raise PayloadTooLargeError(
            f"PDF has {page_count} pages; the limit is {settings.max_pages}."
        )

    if transport is None:
        if not settings.llm_configured:
            raise LLMNotConfiguredError(
                "No LLM credentials configured. Set GEMINI_API_KEY to enable "
                "/extract/llm. The deterministic endpoint needs no credentials."
            )
        transport = build_transport(settings)

    payload = call_with_retries(
        transport,
        pdf_bytes=data,
        system_instruction=SYSTEM_INSTRUCTION,
        user_prompt=USER_PROMPT,
        response_schema=RESPONSE_SCHEMA,
        max_retries=settings.llm_max_retries,
    )

    invoices, warnings = _coerce_invoices(payload)

    issues = []
    for invoice in invoices:
        issues.extend(validate_invoice(invoice))

    meta = ExtractionMeta(
        method="llm",
        filename=filename,
        page_count=page_count,
        text_source="none",  # the model read the PDF directly
        duration_ms=int((time.perf_counter() - started) * 1000),
        model=getattr(transport, "model_name", None),
        warnings=warnings,
    )
    return ExtractionResult(meta=meta, invoices=invoices, validation=issues)


def _page_count(data: bytes) -> int:
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        return doc.page_count
    finally:
        doc.close()


def _coerce_invoices(payload: dict[str, Any]) -> tuple[list[Invoice], list[str]]:
    """Validate and clean the model's JSON into the shared schema."""
    raw_invoices = payload.get("invoices")
    if raw_invoices is None and "invoice_number" in payload:
        raw_invoices = [payload]  # single-object reply
    if not isinstance(raw_invoices, list):
        raise LLMResponseError(
            "The model's JSON has no 'invoices' array.", detail=str(payload)[:500]
        )

    warnings: list[str] = []
    invoices: list[Invoice] = []
    for index, raw in enumerate(raw_invoices):
        if not isinstance(raw, dict):
            warnings.append(f"Invoice {index} in the LLM response was not an object.")
            continue
        cleaned = _clean(raw)
        try:
            invoices.append(Invoice.model_validate(cleaned))
        except ValidationError as exc:
            warnings.append(
                f"Invoice {index} failed schema validation and was dropped: "
                f"{exc.error_count()} error(s)."
            )
            logger.warning("LLM invoice %s failed validation: %s", index, exc)

    if not invoices:
        raise LLMResponseError(
            "The model returned no invoice that satisfies the schema.",
            detail="; ".join(warnings) or None,
        )

    deduped = _dedupe(invoices)
    if len(deduped) < len(invoices):
        warnings.append(
            f"Collapsed {len(invoices) - len(deduped)} duplicate invoice "
            "object(s) sharing an invoice number."
        )
    return deduped, warnings


def _dedupe(invoices: list[Invoice]) -> list[Invoice]:
    """Guard against the model emitting one invoice per page.

    The prompt forbids it, but a prompt is not a guarantee; the keep-first rule
    makes the multi-page contract hold regardless.
    """
    seen: set[str] = set()
    out: list[Invoice] = []
    for invoice in invoices:
        key = (invoice.invoice_number or "").strip().upper()
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        out.append(invoice)
    return out


def _clean(node: Any, key: Optional[str] = None) -> Any:
    """Recursively normalise the model's values.

    Blank strings and the literal strings "null"/"n/a" become ``None`` so that
    "the model didn't find it" is expressed the same way as in Flow 1.
    """
    if isinstance(node, dict):
        cleaned = {k: _clean(v, k) for k, v in node.items()}
        if key == "additional_fields":
            return {
                k: squeeze(str(v))
                for k, v in cleaned.items()
                if v is not None and squeeze(str(v))
            }
        return cleaned

    if isinstance(node, list):
        return [_clean(item) for item in node]

    if node is None:
        return None

    if isinstance(node, str):
        text = squeeze(node)
        if not text or text.lower() in {"null", "none", "n/a", "na", "nil", "-"}:
            return None
        return _clean_scalar(text, key)

    if key in _DECIMAL_FIELDS:
        return parse_decimal(node)
    return node


def _clean_scalar(text: str, key: Optional[str]) -> Any:
    if key in _DECIMAL_FIELDS:
        return parse_decimal(text)
    if key in _DATE_FIELDS:
        return to_iso(text) or None
    if key == "gstin":
        match = P.GSTIN_RE.search(text.upper().replace(" ", ""))
        return match.group(1) if match else None
    if key == "pan":
        match = P.PAN_RE.search(text.upper().replace(" ", ""))
        return match.group(1) if match else None
    if key == "vehicle_number":
        compact = re.sub(r"[\s-]", "", text.upper())
        return compact if P.looks_like_vehicle(compact) else text
    if key == "eway_bill_number":
        match = P.EWAY_RE.search(text)
        return match.group(1) if match else None
    if key == "hsn_sac":
        match = P.HSN_RE.search(text)
        return match.group(1) if match else None
    if key == "irn":
        match = P.IRN_RE.search(text)
        return match.group(1).lower() if match else None
    return text
