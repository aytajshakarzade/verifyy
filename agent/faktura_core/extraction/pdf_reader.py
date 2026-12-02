"""Reads a PDF page by page into lines of positioned tokens.

Text-based pages use the PDF text layer. Pages without a usable text layer
are rendered and passed to OCR (if an engine is available). The result keeps
page numbers, line numbers and per-token confidence so every extracted value
can point to its evidence.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from .normalize import is_number_token

MIN_TEXT_CHARS = 25          # fewer characters than this => treat page as scanned
OCR_DPI = 300


class PdfReadError(Exception):
    """The file could not be opened as a PDF (damaged, encrypted, not a PDF)."""


@dataclass
class Token:
    text: str
    x0: float
    x1: float
    conf: float | None


@dataclass
class Line:
    page: int
    line_no: int          # 1-based within page
    tokens: list[Token]
    source: str           # "text_layer" | "ocr"

    @property
    def text(self) -> str:
        return " ".join(t.text for t in self.tokens)

    @property
    def min_conf(self) -> float | None:
        confs = [t.conf for t in self.tokens if t.conf is not None]
        return min(confs) if confs else None


@dataclass
class PageText:
    page: int
    source: str                      # "text_layer" | "ocr" | "none"
    lines: list[Line]
    char_count: int
    mean_conf: float | None = None
    note: str | None = None


@dataclass
class DocumentText:
    file_name: str
    sha256: str
    page_count: int
    pages: list[PageText]
    ocr_engine: str | None = None
    ocr_languages: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def method(self) -> str:
        sources = {p.source for p in self.pages if p.source != "none"}
        if sources == {"ocr"}:
            return "ocr"
        return "pdf_text_layer" if sources else "pdf_text_layer"

    @property
    def lines(self) -> list[Line]:
        return [ln for p in self.pages for ln in p.lines]

    @property
    def used_ocr(self) -> bool:
        return any(p.source == "ocr" for p in self.pages)


def _group_lines(words: list[tuple[str, float, float, float, float, float | None]], page: int, source: str) -> list[Line]:
    """words: (text, x0, x1, top, bottom, conf). Groups by vertical overlap, sorts by x, merges
    digit groups separated by a single narrow space (e.g. '1 234,50')."""
    words = sorted(words, key=lambda w: (round(w[3], 1), w[1]))
    rows: list[list] = []
    for w in words:
        mid = (w[3] + w[4]) / 2
        for row in rows:
            if row[0] <= mid <= row[1]:
                row[2].append(w)
                row[0] = min(row[0], w[3])
                row[1] = max(row[1], w[4])
                break
        else:
            rows.append([w[3], w[4], [w]])
    rows.sort(key=lambda r: r[0])
    lines = []
    for i, (top, bottom, ws) in enumerate(rows, start=1):
        ws.sort(key=lambda w: w[1])
        tokens: list[Token] = []
        for text, x0, x1, t, b, conf in ws:
            h = max(b - t, 1.0)
            if tokens and is_number_token(tokens[-1].text) and text[:1].isdigit() \
                    and (x0 - tokens[-1].x1) < 0.5 * h and len(tokens[-1].text.replace("-", "")) <= 3 \
                    and (len(text) == 3 or text[3:4] in (",", ".")):
                prev = tokens[-1]
                c = min(x for x in (prev.conf, conf) if x is not None) if (prev.conf or conf) else None
                tokens[-1] = Token(prev.text + " " + text, prev.x0, x1, c)
                continue
            tokens.append(Token(text, x0, x1, conf))
        lines.append(Line(page=page, line_no=i, tokens=tokens, source=source))
    return lines


def read_pdf(path: str | Path, *, ocr_engine=None, max_pages: int = 30) -> DocumentText:
    import pdfplumber

    p = Path(path)
    data = p.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    try:
        pdf = pdfplumber.open(str(p))
    except Exception as exc:  # noqa: BLE001
        raise PdfReadError("The file could not be opened as a PDF.") from exc
    pages: list[PageText] = []
    warnings: list[str] = []
    try:
        n = len(pdf.pages)
        if n == 0:
            raise PdfReadError("The PDF has no pages.")
        if n > max_pages:
            raise PdfReadError(f"The PDF has {n} pages; the limit is {max_pages}.")
        for idx, page in enumerate(pdf.pages, start=1):
            try:
                words = page.extract_words(keep_blank_chars=False, use_text_flow=False, x_tolerance=1.5)
            except Exception:  # noqa: BLE001
                words = []
            chars = sum(len(w["text"]) for w in words)
            if chars >= MIN_TEXT_CHARS:
                lines = _group_lines([(w["text"], w["x0"], w["x1"], w["top"], w["bottom"], None) for w in words],
                                     idx, "text_layer")
                pages.append(PageText(idx, "text_layer", lines, chars))
                continue
            if ocr_engine is None:
                pages.append(PageText(idx, "none", [], chars, note="no text layer and no OCR engine available"))
                warnings.append(f"page {idx}: no text layer; OCR not available")
                continue
            try:
                image = _render(p, idx - 1)
                ow = ocr_engine.recognize(image)
            except Exception as exc:  # noqa: BLE001
                pages.append(PageText(idx, "none", [], chars, note=f"OCR failed: {type(exc).__name__}"))
                warnings.append(f"page {idx}: OCR failed")
                continue
            lines = _group_lines([(w.text, w.x0, w.x1, w.top, w.bottom, w.conf) for w in ow], idx, "ocr")
            confs = [w.conf for w in ow if w.conf is not None]
            pages.append(PageText(idx, "ocr", lines, sum(len(w.text) for w in ow),
                                  mean_conf=sum(confs) / len(confs) if confs else None))
    finally:
        pdf.close()
    return DocumentText(
        file_name=p.name, sha256=sha, page_count=len(pages), pages=pages,
        ocr_engine=getattr(ocr_engine, "name", None) if any(pg.source == "ocr" for pg in pages) else None,
        ocr_languages=list(getattr(ocr_engine, "languages", []) or []) if any(pg.source == "ocr" for pg in pages) else [],
        warnings=warnings,
    )


def _render(path: Path, index: int):
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(path))
    try:
        page = doc[index]
        image = page.render(scale=OCR_DPI / 72).to_pil()
        return image.convert("L")
    finally:
        doc.close()
