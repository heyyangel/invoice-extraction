"""Domain exceptions mapped to HTTP responses in app.api.routes."""
from __future__ import annotations


class InvoiceExtractionError(Exception):
    """Base class for all errors this service raises deliberately."""

    status_code = 500
    code = "extraction_error"

    def __init__(self, message: str, *, detail: object | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


class InvalidPDFError(InvoiceExtractionError):
    status_code = 400
    code = "invalid_pdf"


class PayloadTooLargeError(InvoiceExtractionError):
    status_code = 413
    code = "payload_too_large"


class NoTextLayerError(InvoiceExtractionError):
    """Scanned PDF and no usable OCR engine is available."""

    status_code = 422
    code = "no_text_layer"


class LLMNotConfiguredError(InvoiceExtractionError):
    status_code = 503
    code = "llm_not_configured"


class LLMRequestError(InvoiceExtractionError):
    status_code = 502
    code = "llm_request_failed"


class LLMResponseError(InvoiceExtractionError):
    """The LLM answered, but not with usable structured data."""

    status_code = 502
    code = "llm_invalid_response"
