"""Turn PDF bytes into a :class:`DocumentLayout`.

Responsibilities kept here (and nowhere else):
  * validating that the bytes really are a PDF we can open;
  * deciding, per page, whether to trust the text layer or run OCR;
  * converting PyMuPDF / OCR coordinates into the shared layout model.
"""
from __future__ import annotations

import logging
from typing import Optional

import pymupdf

from app.config import Settings, get_settings
from app.errors import InvalidPDFError, NoTextLayerError, PayloadTooLargeError
from app.pdf import ocr as ocr_module
from app.pdf.layout import DocumentLayout, PageLayout, build_lines

logger = logging.getLogger(__name__)

PDF_MAGIC = b"%PDF-"


def validate_pdf_bytes(data: bytes, settings: Optional[Settings] = None) -> None:
    settings = settings or get_settings()
    if not data:
        raise InvalidPDFError("Uploaded file is empty.")
    if len(data) > settings.max_upload_bytes:
        raise PayloadTooLargeError(
            f"File is {len(data)} bytes; the limit is {settings.max_upload_bytes}."
        )
    # Some generators emit junk before the header, so search a small window.
    if PDF_MAGIC not in data[:1024]:
        raise InvalidPDFError("File does not look like a PDF (missing %PDF- header).")


def load_document(
    data: bytes,
    filename: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> DocumentLayout:
    """Open the PDF and return its geometry-aware layout."""
    settings = settings or get_settings()
    validate_pdf_bytes(data, settings)

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001 - any MuPDF failure is a bad PDF
        raise InvalidPDFError(f"Could not open PDF: {exc}") from exc

    try:
        if doc.page_count == 0:
            raise InvalidPDFError("PDF contains no pages.")
        if doc.page_count > settings.max_pages:
            raise PayloadTooLargeError(
                f"PDF has {doc.page_count} pages; the limit is {settings.max_pages}."
            )

        engine: Optional[ocr_module.OCREngine] | str = "unresolved"
        pages: list[PageLayout] = []

        for index in range(doc.page_count):
            page = doc.load_page(index)
            raw_words = [
                (w[0], w[1], w[2], w[3], w[4]) for w in page.get_text("words")
            ]
            char_count = len("".join(w[4] for w in raw_words).strip())

            if char_count >= settings.scanned_char_threshold:
                lines = build_lines(raw_words, index + 1)
                source = "text_layer"
            else:
                if engine == "unresolved":
                    engine = ocr_module.get_engine(settings.ocr_engine)
                if engine is None:
                    raise NoTextLayerError(
                        f"Page {index + 1} has no text layer and no OCR engine is "
                        "available. Install an OCR engine "
                        "(pip install rapidocr-onnxruntime, or Tesseract) "
                        "or set OCR_ENGINE accordingly."
                    )
                lines = _ocr_page(page, engine, settings, index + 1)
                source = "ocr"

            pages.append(
                PageLayout(
                    number=index + 1,
                    width=float(page.rect.width),
                    height=float(page.rect.height),
                    lines=lines,
                    source=source,
                )
            )

        return DocumentLayout(pages=pages, filename=filename)
    finally:
        doc.close()


def _ocr_page(
    page: "pymupdf.Page",
    engine: ocr_module.OCREngine,
    settings: Settings,
    page_number: int,
):
    """Rasterise a page, OCR it, and map pixel boxes back to PDF points."""
    pixmap = page.get_pixmap(dpi=settings.ocr_dpi)
    png = pixmap.tobytes("png")
    try:
        words_px = engine.image_words(png)
    except Exception as exc:  # noqa: BLE001
        logger.exception("OCR failed on page %s", page_number)
        raise NoTextLayerError(f"OCR failed on page {page_number}: {exc}") from exc

    scale_x = float(page.rect.width) / pixmap.width if pixmap.width else 1.0
    scale_y = float(page.rect.height) / pixmap.height if pixmap.height else 1.0
    scaled = [
        (x0 * scale_x, y0 * scale_y, x1 * scale_x, y1 * scale_y, text)
        for (x0, y0, x1, y1, text) in words_px
    ]
    return build_lines(scaled, page_number)


def page_images(data: bytes, dpi: int = 150) -> list[bytes]:
    """Render each page to PNG. Used by diagnostics, not by extraction."""
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        return [doc.load_page(i).get_pixmap(dpi=dpi).tobytes("png")
                for i in range(doc.page_count)]
    finally:
        doc.close()
