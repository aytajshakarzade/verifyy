"""OCR engines behind one small interface.

Order of preference (configurable with FAKTURA_OCR_ENGINE=tesseract|rapidocr|none):
1. Tesseract (pytesseract + the tesseract binary). Best for Azerbaijani/Russian
   when the 'aze' and 'rus' language packs are installed.
2. RapidOCR (pip-only, works offline on Windows). Its bundled model reads
   Latin letters and digits; it does NOT read Cyrillic or the letter 'ə'
   reliably. Used only as a fallback, and the result says so.

Each engine returns words with a bounding box and a 0..1 confidence.
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass


@dataclass
class OcrWord:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    conf: float | None


class OcrUnavailable(RuntimeError):
    pass


class TesseractEngine:
    name = "tesseract"

    def __init__(self, languages: list[str] | None = None):
        import pytesseract  # noqa: F401  (optional dependency)
        self._pt = pytesseract
        cmd = os.environ.get("TESSERACT_CMD")
        if not cmd and os.name == "nt":
            for c in (r"C:\Program Files\Tesseract-OCR\tesseract.exe", r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"):
                if os.path.exists(c):
                    cmd = c
                    break
        if cmd:
            pytesseract.pytesseract.tesseract_cmd = cmd
        elif not shutil.which("tesseract"):
            raise OcrUnavailable("tesseract binary not found")
        try:
            installed = set(pytesseract.get_languages(config=""))
        except Exception as exc:  # noqa: BLE001
            raise OcrUnavailable(f"tesseract not usable: {exc}") from exc
        wanted = languages or os.environ.get("FAKTURA_OCR_LANGS", "aze+rus+eng").split("+")
        self.languages = [lang for lang in wanted if lang in installed] or (["eng"] if "eng" in installed else [])
        if not self.languages:
            raise OcrUnavailable("no usable tesseract language pack")
        self.missing_languages = [lang for lang in wanted if lang not in installed]

    def recognize(self, image) -> list[OcrWord]:
        timeout = max(3, min(60, int(os.environ.get("FAKTURA_OCR_TIMEOUT_SECONDS", "15"))))
        data = self._pt.image_to_data(image, lang="+".join(self.languages), config="--psm 6",
                                      output_type=self._pt.Output.DICT, timeout=timeout)
        words = []
        for i, text in enumerate(data["text"]):
            text = (text or "").strip()
            if not text:
                continue
            conf = float(data["conf"][i])
            left, top, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
            words.append(OcrWord(text, left, left + w, top, top + h, None if conf < 0 else conf / 100))
        return words


class RapidOcrEngine:
    name = "rapidocr"
    languages = ["latin-digits (bundled model)"]
    missing_languages: list[str] = []

    def __init__(self):
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as exc:
            raise OcrUnavailable("rapidocr-onnxruntime not installed") from exc
        self._ocr = RapidOCR()

    def recognize(self, image) -> list[OcrWord]:
        import numpy as np
        result, _ = self._ocr(np.array(image.convert("RGB")))
        words = []
        for box, text, score in result or []:
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            x0, x1, top, bottom = min(xs), max(xs), min(ys), max(ys)
            parts = text.split()
            total = max(sum(len(p) for p in parts) + len(parts) - 1, 1)
            pos = 0
            for p in parts:  # split a text box into words, interpolating x positions
                wx0 = x0 + (x1 - x0) * pos / total
                pos += len(p)
                wx1 = x0 + (x1 - x0) * pos / total
                pos += 1
                words.append(OcrWord(p, wx0, wx1, top, bottom, float(score)))
        return words


def get_engine(preference: str | None = None):
    """Return the first available engine, or None (then scanned pages are reported unreadable)."""
    pref = (preference or os.environ.get("FAKTURA_OCR_ENGINE") or "auto").lower()
    order = {"auto": ["tesseract", "rapidocr"], "tesseract": ["tesseract"], "rapidocr": ["rapidocr"], "none": []}[pref]
    errors = []
    for name in order:
        try:
            return TesseractEngine() if name == "tesseract" else RapidOcrEngine()
        except (OcrUnavailable, ImportError) as exc:
            errors.append(f"{name}: {exc}")
    return None


def describe_engines() -> dict:
    info = {}
    for name, cls in (("tesseract", TesseractEngine), ("rapidocr", RapidOcrEngine)):
        try:
            e = cls()
            info[name] = {"available": True, "languages": e.languages, "missing_languages": e.missing_languages}
        except (OcrUnavailable, ImportError) as exc:
            info[name] = {"available": False, "reason": str(exc)}
    return info
