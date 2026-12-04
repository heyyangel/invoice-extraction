"""HTTP surface. Routes stay thin: validate the upload, call a pipeline,
translate domain errors into responses. No extraction logic lives here.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.errors import InvalidPDFError, InvoiceExtractionError
from app.extraction.deterministic import pipeline as deterministic_pipeline
from app.extraction.llm import pipeline as llm_pipeline
from app.schemas.invoice import ErrorResponse, ExtractionResult

logger = logging.getLogger(__name__)
router = APIRouter()

_ERROR_RESPONSES = {
    400: {"model": ErrorResponse},
    413: {"model": ErrorResponse},
    422: {"model": ErrorResponse},
    502: {"model": ErrorResponse},
    503: {"model": ErrorResponse},
}


async def _read_upload(file: UploadFile, settings: Settings) -> bytes:
    """Read the upload with a hard size ceiling, streaming in chunks.

    Reading in chunks means a 2 GB upload is rejected after one megabyte
    instead of after it has all been buffered in memory.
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
            from app.errors import PayloadTooLargeError

            raise PayloadTooLargeError(
                f"Upload exceeds the {settings.max_upload_bytes}-byte limit."
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.get("/health", tags=["meta"], summary="Liveness and capability probe")
def health(settings: Settings = Depends(get_settings)) -> dict:
    """Report which pipelines are actually usable in this deployment."""
    from app.pdf import ocr as ocr_module

    engine = ocr_module.get_engine(settings.ocr_engine)
    return {
        "status": "ok",
        "deterministic_available": True,
        "llm_available": settings.llm_configured,
        "llm_model": settings.gemini_model if settings.llm_configured else None,
        "ocr_engine": engine.name if engine else None,
    }


@router.post(
    "/extract/deterministic",
    response_model=ExtractionResult,
    responses=_ERROR_RESPONSES,
    tags=["extraction"],
    summary="Flow 1 - rule-based extraction (no LLM)",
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
    return deterministic_pipeline.extract(data, filename=file.filename, settings=settings)


@router.post(
    "/extract/llm",
    response_model=ExtractionResult,
    responses=_ERROR_RESPONSES,
    tags=["extraction"],
    summary="Flow 2 - PDF sent directly to a PDF-capable LLM",
)
async def extract_llm(
    file: UploadFile = File(..., description="Invoice PDF"),
    settings: Settings = Depends(get_settings),
) -> ExtractionResult:
    """Upload the original PDF bytes to the model and validate its JSON.

    Returns 503 if no LLM credentials are configured.
    """
    data = await _read_upload(file, settings)
    return llm_pipeline.extract(data, filename=file.filename, settings=settings)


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
