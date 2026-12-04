import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SAMPLES = ROOT / "invoice_pdfs"

# Sample PDFs that have a usable text layer. The two scanned files are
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


@pytest.fixture(scope="session")
def samples_dir() -> Path:
    if not SAMPLES.is_dir():
        pytest.skip("sample invoice_pdfs/ directory is not present")
    return SAMPLES


def read_sample(name: str) -> bytes:
    path = SAMPLES / name
    if not path.is_file():
        pytest.skip(f"sample {name} is not present")
    return path.read_bytes()


@pytest.fixture(params=TEXT_LAYER_SAMPLES)
def text_layer_pdf(request) -> tuple[str, bytes]:
    return request.param, read_sample(request.param)


@pytest.fixture(scope="session")
def no_ocr_settings():
    """Settings with OCR disabled, so unit tests never load an OCR model."""
    from app.config import Settings

    return Settings(ocr_engine="none", gemini_api_key=None)
