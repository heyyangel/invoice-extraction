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
    ocr_engine: Literal["auto", "rapidocr", "tesseract", "none"] = "auto"
    ocr_dpi: int = 300
    # A page whose text layer has fewer characters than this is treated as
    # scanned and routed through OCR.
    scanned_char_threshold: int = 200

    # --- LLM (Flow 2) ---------------------------------------------------
    llm_provider: Literal["gemini"] = "gemini"
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    llm_timeout_seconds: float = 120.0
    llm_max_retries: int = 2
    # Gemini accepts PDFs inline up to ~20MB; larger ones go via the Files API.
    llm_inline_limit_bytes: int = 15 * 1024 * 1024

    @property
    def llm_configured(self) -> bool:
        return bool(self.gemini_api_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
