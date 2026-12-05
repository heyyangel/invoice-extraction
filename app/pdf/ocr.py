"""Conventional (non-LLM) OCR for scanned pages.

Two engines sit behind one interface:

* **Tesseract** via pytesseract (preferred) -- requires the binary on PATH;
  ``image_to_data`` gives per-word boxes with confidences.
* **RapidOCR** (ONNX Runtime) -- pip-installable with no system dependency, so
  the scanned path still works where Tesseract is not installed.

Both return boxes in *image* pixel space; we scale back to PDF points so that
OCR pages and text-layer pages are interchangeable downstream.
"""
from __future__ import annotations

import logging
from typing import Optional, Protocol

logger = logging.getLogger(__name__)

RawWord = tuple[float, float, float, float, str]


class OCREngine(Protocol):
    name: str

    def image_words(self, png_bytes: bytes) -> list[RawWord]:
        """Return ``(x0, y0, x1, y1, text)`` in image pixel coordinates."""


class RapidOCREngine:
    name = "rapidocr"

    def __init__(self) -> None:
        try:
            from rapidocr_onnxruntime import RapidOCR  # type: ignore
        except ImportError:  # pragma: no cover - import guard
            from rapidocr import RapidOCR  # type: ignore
        self._engine = RapidOCR()

    def image_words(self, png_bytes: bytes) -> list[RawWord]:
        import io

        import numpy as np
        from PIL import Image

        image = Image.open(io.BytesIO(png_bytes)).convert("RGB")
        result = self._engine(np.array(image))
        boxes = _rapidocr_rows(result)

        words: list[RawWord] = []
        for box, text in boxes:
            text = (text or "").strip()
            if not text:
                continue
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
            words.extend(_split_box(min(xs), min(ys), max(xs), max(ys), text))
        return words


def _rapidocr_rows(result: object) -> list[tuple[list, str]]:
    """Normalise RapidOCR's return value across its two API generations."""
    # v1: (list_of_[box, text, score], elapsed) ; v2: an object with .boxes/.txts
    if isinstance(result, tuple):
        result = result[0]
    if result is None:
        return []
    if hasattr(result, "boxes") and hasattr(result, "txts"):
        return list(zip(result.boxes or [], result.txts or []))  # type: ignore[arg-type]
    rows = []
    for item in result:  # type: ignore[union-attr]
        if len(item) >= 2:
            rows.append((item[0], item[1]))
    return rows


def _split_box(x0: float, y0: float, x1: float, y1: float, text: str) -> list[RawWord]:
    """Split a multi-word OCR box into words by proportional character width.

    RapidOCR returns a box per *text line*, but the layout model and the column
    logic want words. Splitting on character count is approximate but keeps the
    left-to-right ordering and column assignment correct, which is all the
    downstream rules depend on.
    """
    tokens = text.split()
    if len(tokens) <= 1:
        return [(x0, y0, x1, y1, text.strip())]

    total_chars = sum(len(t) for t in tokens) + (len(tokens) - 1)
    width = x1 - x0
    out: list[RawWord] = []
    cursor = 0
    for token in tokens:
        start = x0 + width * (cursor / total_chars)
        cursor += len(token)
        end = x0 + width * (cursor / total_chars)
        cursor += 1  # the space
        out.append((start, y0, end, y1, token))
    return out


class TesseractEngine:
    name = "tesseract"

    def __init__(self) -> None:
        import pytesseract  # type: ignore

        # Raises if the binary is missing -- fail at construction, not per page.
        pytesseract.get_tesseract_version()
        self._pytesseract = pytesseract

    def image_words(self, png_bytes: bytes) -> list[RawWord]:
        import io

        from PIL import Image

        image = Image.open(io.BytesIO(png_bytes))
        data = self._pytesseract.image_to_data(
            image, output_type=self._pytesseract.Output.DICT
        )
        words: list[RawWord] = []
        for i, text in enumerate(data["text"]):
            text = (text or "").strip()
            if not text:
                continue
            try:
                confidence = float(data["conf"][i])
            except (TypeError, ValueError):
                confidence = 0.0
            if confidence < 30:
                continue
            x, y = float(data["left"][i]), float(data["top"][i])
            w, h = float(data["width"][i]), float(data["height"][i])
            words.append((x, y, x + w, y + h, text))
        return words


_ENGINES = {"rapidocr": RapidOCREngine, "tesseract": TesseractEngine}
# Tesseract first: it is the project's nominated OCR engine. RapidOCR is
# the fallback because it installs from pip with no system dependency,
# which keeps the scanned path working where Tesseract is absent.
_AUTO_ORDER = ("tesseract", "rapidocr")

_cache: dict[str, Optional[OCREngine]] = {}


def get_engine(preference: str = "auto") -> Optional[OCREngine]:
    """Return a ready OCR engine, or ``None`` if none can be loaded.

    The result (including the ``None``) is cached: model loading is expensive
    and a missing engine should not be retried on every request.
    """
    if preference == "none":
        return None
    if preference in _cache:
        return _cache[preference]

    candidates = _AUTO_ORDER if preference == "auto" else (preference,)
    engine: Optional[OCREngine] = None
    for name in candidates:
        factory = _ENGINES.get(name)
        if factory is None:
            continue
        try:
            engine = factory()  # type: ignore[assignment]
            logger.info("OCR engine ready: %s", name)
            break
        except Exception as exc:  # noqa: BLE001 - any failure means "unavailable"
            logger.warning("OCR engine %s unavailable: %s", name, exc)

    _cache[preference] = engine
    return engine
