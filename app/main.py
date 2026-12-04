"""FastAPI application factory."""
from __future__ import annotations

import logging

from fastapi import FastAPI

from app.api.routes import install_exception_handlers, router
from app.config import get_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)

DESCRIPTION = """\
Two fully independent invoice extraction pipelines behind one schema.

* `POST /extract/deterministic` - rule-based: PDF geometry, table structure,
  label anchors and regex, with conventional OCR for scanned pages. No LLM.
* `POST /extract/llm` - sends the original PDF to a PDF-capable model and
  validates the structured JSON it returns.

Both return the identical `ExtractionResult` shape, so their outputs can be
diffed field by field. Values that could not be found are `null`, never
guessed; financial checks are reported in `validation` and never applied to
the extracted figures.
"""


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        description=DESCRIPTION,
        version="1.0.0",
    )
    app.include_router(router)
    install_exception_handlers(app)
    return app


app = create_app()
