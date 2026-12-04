"""Error handling in the loader and the API surface."""
import pytest

from app.config import Settings
from app.errors import InvalidPDFError, NoTextLayerError, PayloadTooLargeError
from app.extraction.deterministic import pipeline
from app.pdf.loader import load_document, validate_pdf_bytes
from tests.conftest import read_sample


def test_empty_upload_is_rejected():
    with pytest.raises(InvalidPDFError):
        validate_pdf_bytes(b"")


def test_non_pdf_is_rejected():
    with pytest.raises(InvalidPDFError):
        validate_pdf_bytes(b"this is a plain text file, not a PDF")


def test_oversized_upload_is_rejected():
    settings = Settings(max_upload_bytes=10)
    with pytest.raises(PayloadTooLargeError):
        validate_pdf_bytes(b"%PDF-1.4" + b"x" * 100, settings)


def test_truncated_pdf_is_rejected():
    with pytest.raises(InvalidPDFError):
        load_document(b"%PDF-1.4\nbroken")


def test_page_limit_is_enforced():
    settings = Settings(max_pages=0, ocr_engine="none")
    with pytest.raises(PayloadTooLargeError):
        load_document(read_sample("INV-1573.pdf"), settings=settings)


def test_scanned_pdf_without_ocr_reports_clearly():
    """A scanned page with no OCR engine must fail loudly, not silently empty."""
    settings = Settings(ocr_engine="none")
    with pytest.raises(NoTextLayerError) as excinfo:
        pipeline.extract(read_sample("13203.pdf"), settings=settings)
    assert "no text layer" in str(excinfo.value).lower()
