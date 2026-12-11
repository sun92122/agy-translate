"""OCR fallback providers for scanned / image-only PDFs."""

from __future__ import annotations

import importlib.util
import shutil
from typing import Protocol

import pymupdf
from pydantic import BaseModel

from agy_translate.pdf_engine.ir import BBox


class OCRBlock(BaseModel):
    """Single recognized text region returned by an OCR provider."""

    bbox: BBox
    text: str
    confidence: float = 1.0


class OCRProvider(Protocol):
    """Protocol for pluggable page-level OCR extraction."""

    last_warning: str | None

    def extract_page_blocks(self, page: pymupdf.Page, page_index: int) -> list[OCRBlock]:
        """Extract recognized text blocks with PDF-point bounding boxes."""
        ...


class DefaultOCRProvider:
    """Graceful OCR fallback trying rapidocr_onnxruntime, then Tesseract via PyMuPDF."""

    def __init__(self) -> None:
        self.last_warning: str | None = None
        self._rapidocr: object | None = None
        self._rapidocr_checked = False

    def _get_rapidocr(self) -> object | None:
        if self._rapidocr_checked:
            return self._rapidocr
        self._rapidocr_checked = True
        if importlib.util.find_spec("rapidocr_onnxruntime") is None:
            return None
        try:
            from rapidocr_onnxruntime import RapidOCR

            self._rapidocr = RapidOCR()
        except Exception as exc:  # pragma: no cover - optional runtime dependency
            self.last_warning = f"RapidOCR initialization failed: {exc}"
            self._rapidocr = None
        return self._rapidocr

    def extract_page_blocks(self, page: pymupdf.Page, page_index: int) -> list[OCRBlock]:
        """Extract OCR text blocks from a scanned page using available local engines."""
        self.last_warning = None

        rapid = self._get_rapidocr()
        if rapid is not None:
            dpi = 200
            scale = 72.0 / dpi
            pix = page.get_pixmap(dpi=dpi)
            img_bytes = pix.tobytes("png")
            result, _ = rapid(img_bytes)  # type: ignore[operator]
            if not result:
                return []
            blocks: list[OCRBlock] = []
            for item in result:
                pts, text, conf = item[0], str(item[1]).strip(), float(item[2])
                if not text:
                    continue
                xs = [float(p[0]) * scale for p in pts]
                ys = [float(p[1]) * scale for p in pts]
                blocks.append(
                    OCRBlock(
                        bbox=BBox(x0=min(xs), y0=min(ys), x1=max(xs), y1=max(ys)),
                        text=text,
                        confidence=conf,
                    )
                )
            return blocks

        if shutil.which("tesseract") is not None:
            try:
                tp = page.get_textpage_ocr(dpi=200, full=True)
                raw_dict = page.get_text("dict", textpage=tp)
                ocr_blocks: list[OCRBlock] = []
                for blk in raw_dict.get("blocks", []):
                    if blk.get("type", 0) != 0:
                        continue
                    lines_text: list[str] = []
                    for line in blk.get("lines", []):
                        line_str = "".join(str(sp.get("text", "")) for sp in line.get("spans", []))
                        if line_str.strip():
                            lines_text.append(line_str.strip())
                    joined = " ".join(lines_text).strip()
                    if not joined:
                        continue
                    x0, y0, x1, y1 = blk["bbox"]
                    ocr_blocks.append(
                        OCRBlock(
                            bbox=BBox(x0=float(x0), y0=float(y0), x1=float(x1), y1=float(y1)),
                            text=joined,
                            confidence=0.85,
                        )
                    )
                return ocr_blocks
            except Exception as exc:  # pragma: no cover - depends on external tesseract binary
                self.last_warning = f"Tesseract OCR failed on page {page_index + 1}: {exc}"
                return []

        self.last_warning = (
            "No local OCR engine detected (install optional 'agy-translate[ocr]' for RapidOCR "
            "or install system 'tesseract') — scanned pages yielded no OCR text."
        )
        return []
