"""HTTP surface.

Routes stay thin: validate the upload, call the pipeline, translate domain
errors into responses. No extraction logic lives here.
"""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from app.config import Settings, get_settings
from app.errors import InvalidPDFError, InvoiceExtractionError, PayloadTooLargeError
from app.extraction.deterministic import pipeline
from app.schemas.invoice import ErrorResponse, ExtractionResult

logger = logging.getLogger(__name__)
router = APIRouter()

_ERROR_RESPONSES = {
    400: {"model": ErrorResponse},
    413: {"model": ErrorResponse},
    422: {"model": ErrorResponse},
}


async def _read_upload(file: UploadFile, settings: Settings) -> bytes:
    """Read the upload with a hard size ceiling, in chunks.

    Chunked reading means an oversized upload is rejected after one megabyte
    instead of after the whole body has been buffered in memory.
    """
    if file.content_type and file.content_type not in (
        "application/pdf", "application/octet-stream", "binary/octet-stream",
    ):
        raise InvalidPDFError(
            f"Unsupported content type {file.content_type!r}; expected a PDF."
        )

    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(1 << 20)
        if not chunk:
            break
        total += len(chunk)
        if total > settings.max_upload_bytes:
            raise PayloadTooLargeError(
                f"Upload exceeds the {settings.max_upload_bytes}-byte limit."
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.get(
    "/",
    include_in_schema=False,
    response_model=None,  # returns a file or a redirect, not a schema
    summary="Single-page extraction UI",
)
def root() -> FileResponse | RedirectResponse:
    """Serve the single-page UI, falling back to the docs if it is absent."""
    index = Path(__file__).resolve().parents[1] / "static" / "index.html"
    if index.is_file():
        return FileResponse(index, media_type="text/html")
    return RedirectResponse(url="/docs")


@router.get("/health", tags=["meta"], summary="Liveness and capability probe")
def health(settings: Settings = Depends(get_settings)) -> dict:
    from app.pdf import ocr as ocr_module

    engine = ocr_module.get_engine(settings.ocr_engine)
    return {
        "status": "ok",
        "ocr_engine": engine.name if engine else None,
        "max_pages": settings.max_pages,
        "max_upload_bytes": settings.max_upload_bytes,
    }


@router.post(
    "/extract/deterministic",
    response_model=ExtractionResult,
    responses=_ERROR_RESPONSES,
    tags=["extraction"],
    summary="Rule-based extraction (no LLM)",
)
async def extract_deterministic(
    file: UploadFile = File(..., description="Invoice PDF"),
    settings: Settings = Depends(get_settings),
) -> ExtractionResult:
    """Extract using PDF geometry, table structure, labels and regex only.

    Scanned pages are routed through conventional OCR. No model API is called
    anywhere on this path.
    """
    data = await _read_upload(file, settings)
    return pipeline.extract(data, filename=file.filename, settings=settings)


def install_exception_handlers(app) -> None:
    @app.exception_handler(InvoiceExtractionError)
    async def _handle(_request, exc: InvoiceExtractionError):  # noqa: ANN202
        logger.info("%s: %s", exc.code, exc.message)
        return JSONResponse(
            status_code=exc.status_code,
            content=ErrorResponse(
                code=exc.code, message=exc.message, detail=exc.detail
            ).model_dump(mode="json"),
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected(_request, exc: Exception):  # noqa: ANN202
        logger.exception("Unhandled error")
        return JSONResponse(
            status_code=500,
            content=ErrorResponse(
                code="internal_error",
                message="An unexpected error occurred while processing the PDF.",
                detail=str(exc) if get_settings().debug else None,
            ).model_dump(mode="json"),
        )
