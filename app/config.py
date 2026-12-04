"""Application configuration, loaded from environment / .env."""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "Invoice Extraction API"
    debug: bool = False

    # --- Upload limits -------------------------------------------------
    max_upload_bytes: int = 20 * 1024 * 1024  # 20 MB
    max_pages: int = 25

    # --- OCR -----------------------------------------------------------
    # "auto" picks the first engine that imports successfully.
    ocr_engine: Literal["auto", "tesseract", "rapidocr", "none"] = "auto"
    ocr_dpi: int = 300
    # A page whose text layer yields fewer characters than this is treated as
    # scanned and routed through OCR.
    scanned_char_threshold: int = 200


@lru_cache
def get_settings() -> Settings:
    return Settings()
