"""FastAPI application factory."""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.routes import install_exception_handlers, router
from app.config import get_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)

DESCRIPTION = """\
Deterministic invoice extraction: PDF geometry, table structure, label anchors
and regex, with conventional OCR for scanned pages. No LLM is called anywhere
on this path.

`POST /extract/deterministic` returns the shared `ExtractionResult` schema.
Fields that could not be located are `null`, never guessed. Financial
cross-checks are reported in `validation` and are never applied to the
extracted figures.
"""


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, description=DESCRIPTION, version="1.0.0")
    app.include_router(router)
    install_exception_handlers(app)

    # The single-page UI. Served from disk; it calls the same public endpoints
    # as any other client, so it holds no extraction logic of its own.
    static_dir = Path(__file__).parent / "static"
    if static_dir.is_dir():
        app.mount("/static", StaticFiles(directory=static_dir), name="static")

    return app


app = create_app()
