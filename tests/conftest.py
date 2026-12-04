import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SAMPLES = ROOT / "invoice_pdfs"

# Sample PDFs that carry a usable text layer. The two scanned files are
# exercised separately and skipped when no OCR engine is installed.
TEXT_LAYER_SAMPLES = [
    "6934.pdf",
    "GJ03BV6630.pdf",
    "INV-1573.pdf",
    "INV-1598.pdf",
    "INVOICE3715.pdf",
    "Invoice_VGIL2526ND1798.pdf",
    "SalesBill_GT_12399.PDF",
    "SalesBill_GT_12642.PDF",
    "SalesBill_GT_5776.PDF",
    "Sales_2775 SANMAT.pdf",
    "Sales_2946.pdf",
]
SCANNED_SAMPLES = ["13203.pdf", "highlighted.pdf"]


def read_sample(name: str) -> bytes:
    path = SAMPLES / name
    if not path.is_file():
        pytest.skip(f"sample {name} is not present")
    return path.read_bytes()


@pytest.fixture(scope="session")
def no_ocr_settings():
    """Settings with OCR disabled, so unit tests never load an OCR model."""
    from app.config import Settings

    return Settings(ocr_engine="none")


# Each sample is extracted ONCE per session and the result reused across the
# assertions below. Re-extracting per assertion was both slow and unstable:
# MuPDF is a native library, and opening ~100 documents in a single process
# intermittently faulted on this platform.
_cache: dict[str, object] = {}


@pytest.fixture(params=TEXT_LAYER_SAMPLES)
def extraction(request, no_ocr_settings):
    from app.extraction.deterministic import pipeline

    name = request.param
    if name not in _cache:
        _cache[name] = pipeline.extract(
            read_sample(name), filename=name, settings=no_ocr_settings
        )
    return name, _cache[name]


@pytest.fixture
def document(extraction):
    """The single invoice document extracted from a sample."""
    name, result = extraction
    assert result.invoices, f"{name}: nothing extracted"
    return name, result.invoices[0]
