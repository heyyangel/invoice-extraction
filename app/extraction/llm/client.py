"""Gemini client wrapper: sends the ORIGINAL PDF bytes, not extracted text.

Why the raw PDF matters: a PDF-native model sees the page the way a human
reviewer does -- column alignment, table rules, stamps, and scanned content
that has no text layer at all. Feeding it ``page.get_text()`` would throw away
exactly the signal that makes Flow 2 a genuinely independent second opinion on
Flow 1, and would make it useless on the scanned samples.

The transport is injectable so the parsing, validation and retry logic can be
tested without network access or credentials.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Optional, Protocol

from app.config import Settings, get_settings
from app.errors import LLMNotConfiguredError, LLMRequestError, LLMResponseError

logger = logging.getLogger(__name__)


class LLMTransport(Protocol):
    """Minimal surface the pipeline needs; implemented by Gemini and by tests."""

    model_name: str

    def generate(
        self,
        *,
        pdf_bytes: bytes,
        system_instruction: str,
        user_prompt: str,
        response_schema: dict,
    ) -> str:
        """Return the model's raw response text (expected to be JSON)."""


class GeminiTransport:
    """Google Gemini via the google-genai SDK."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self._settings = settings or get_settings()
        if not self._settings.gemini_api_key:
            raise LLMNotConfiguredError(
                "GEMINI_API_KEY is not set. Flow 2 (LLM extraction) is "
                "unavailable; Flow 1 (deterministic) is unaffected."
            )
        try:
            from google import genai  # type: ignore
        except ImportError as exc:  # pragma: no cover - import guard
            raise LLMNotConfiguredError(
                "google-genai is not installed. Run: pip install google-genai"
            ) from exc

        self._genai = genai
        self._client = genai.Client(api_key=self._settings.gemini_api_key)
        self.model_name = self._settings.gemini_model

    def generate(
        self,
        *,
        pdf_bytes: bytes,
        system_instruction: str,
        user_prompt: str,
        response_schema: dict,
    ) -> str:
        from google.genai import types  # type: ignore

        if len(pdf_bytes) <= self._settings.llm_inline_limit_bytes:
            document_part = types.Part.from_bytes(
                data=pdf_bytes, mime_type="application/pdf"
            )
        else:
            # Large PDFs must go through the Files API rather than inline.
            import io

            uploaded = self._client.files.upload(
                file=io.BytesIO(pdf_bytes),
                config={"mime_type": "application/pdf"},
            )
            document_part = uploaded

        response = self._client.models.generate_content(
            model=self.model_name,
            contents=[document_part, user_prompt],
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
                response_schema=response_schema,
                temperature=0.0,
                http_options=types.HttpOptions(
                    timeout=int(self._settings.llm_timeout_seconds * 1000)
                ),
            ),
        )
        text = getattr(response, "text", None)
        if not text:
            raise LLMResponseError(
                "The model returned no text. It may have refused the request "
                "or hit a safety filter.",
                detail=str(getattr(response, "prompt_feedback", None)),
            )
        return text


def build_transport(settings: Optional[Settings] = None) -> LLMTransport:
    settings = settings or get_settings()
    if settings.llm_provider == "gemini":
        return GeminiTransport(settings)
    raise LLMNotConfiguredError(f"Unknown LLM provider: {settings.llm_provider}")


def call_with_retries(
    transport: LLMTransport,
    *,
    pdf_bytes: bytes,
    system_instruction: str,
    user_prompt: str,
    response_schema: dict,
    max_retries: int = 2,
) -> dict[str, Any]:
    """Call the model and parse its JSON, retrying transient failures.

    Retries use exponential backoff and cover both network errors and
    non-JSON responses -- a model that returned prose once will often return
    valid JSON on a second attempt.
    """
    last_error: Optional[Exception] = None

    for attempt in range(max_retries + 1):
        try:
            raw = transport.generate(
                pdf_bytes=pdf_bytes,
                system_instruction=system_instruction,
                user_prompt=user_prompt,
                response_schema=response_schema,
            )
        except LLMNotConfiguredError:
            raise
        except Exception as exc:  # noqa: BLE001 - SDK raises a wide variety
            last_error = exc
            logger.warning("LLM call failed (attempt %s): %s", attempt + 1, exc)
            if attempt < max_retries:
                time.sleep(2 ** attempt)
                continue
            raise LLMRequestError(f"LLM request failed: {exc}") from exc

        try:
            return _parse_json(raw)
        except LLMResponseError as exc:
            last_error = exc
            logger.warning("LLM returned unparseable JSON (attempt %s)", attempt + 1)
            if attempt < max_retries:
                time.sleep(2 ** attempt)
                continue
            raise

    raise LLMRequestError(f"LLM request failed: {last_error}")


def _parse_json(raw: str) -> dict[str, Any]:
    """Parse the model's reply, tolerating a markdown code fence."""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    text = text.strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise LLMResponseError(
            "The model's response was not valid JSON.",
            detail=text[:500],
        ) from exc
    if not isinstance(parsed, dict):
        raise LLMResponseError(
            "The model returned JSON that is not an object.", detail=text[:500]
        )
    return parsed
