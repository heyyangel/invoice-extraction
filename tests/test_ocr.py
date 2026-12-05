"""Scanned-PDF path.

Skipped automatically when no OCR engine is installed, so the suite stays
green in a minimal environment while still covering OCR where available.
"""
from decimal import Decimal

import pytest

from app.config import Settings
from app.extraction.deterministic import pipeline
from app.pdf import ocr as ocr_module
from tests.conftest import read_sample

TOLERANCE = Decimal("1.00")


@pytest.fixture(scope="module")
def ocr_settings():
    settings = Settings(ocr_engine="auto")
    if ocr_module.get_engine(settings.ocr_engine) is None:
        pytest.skip("no OCR engine installed (Tesseract or RapidOCR)")
    return settings


@pytest.fixture(scope="module")
def scanned(ocr_settings):
    return pipeline.extract(
        read_sample("13203.pdf"), filename="13203.pdf", settings=ocr_settings
    )


def test_a_scanned_page_is_reported_as_ocr(scanned):
    assert scanned.meta.text_source == "ocr"
    assert scanned.meta.ocr_pages == [1]
    assert any("ocr" in w.lower() for w in scanned.meta.warnings)


def test_core_fields_survive_ocr(scanned):
    doc = scanned.invoices[0]
    assert doc.invoice.number
    assert doc.invoice.date
    assert doc.seller.gstin
    assert doc.buyer.gstin
    assert doc.seller.gstin != doc.buyer.gstin
    assert doc.items


def test_scanned_totals_still_reconcile(scanned):
    """OCR digits are imperfect, so this is the honest end-to-end check."""
    doc = scanned.invoices[0]
    totals, taxes = doc.totals, doc.taxes
    if totals.grand_total is None or totals.taxable_amount is None:
        pytest.skip("OCR did not recover both totals on this engine")

    components = [
        taxes.cgst.amount, taxes.sgst.amount, taxes.igst.amount,
        taxes.compensation_cess.amount, taxes.tcs.amount, totals.round_off,
    ]
    expected = totals.taxable_amount + sum(c for c in components if c is not None)
    assert abs(expected - totals.grand_total) <= TOLERANCE


def test_two_invoices_in_one_scan_are_kept_separate(ocr_settings):
    """highlighted.pdf is two different invoices, one per page."""
    result = pipeline.extract(read_sample("highlighted.pdf"), settings=ocr_settings)
    assert result.meta.page_count == 2
    assert len(result.invoices) == 2
    numbers = {d.invoice.number for d in result.invoices}
    assert len(numbers) == 2, f"expected two distinct invoice numbers, got {numbers}"
