"""Intermediate Representation (IR) models and JSON serialization."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from agy_translate.models import SectionStatus
from agy_translate.translatability.masking import PlaceholderRecord


class BBox(BaseModel):
    """Axis-aligned PDF bounding box in points."""

    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return max(0.0, self.x1 - self.x0)

    @property
    def height(self) -> float:
        return max(0.0, self.y1 - self.y0)


class SpanInfo(BaseModel):
    """Single styled text span extracted from a PDF line."""

    text: str
    font_name: str
    font_size: float
    flags: int
    color: int
    bbox: BBox


class IRBlock(BaseModel):
    """Physical layout block on a PDF page."""

    block_id: str
    page_index: int
    bbox: BBox
    block_type: str
    raw_text: str
    masked_text: str
    placeholders: list[PlaceholderRecord] = Field(default_factory=list)
    font_size: float
    is_bold: bool
    is_serif: bool
    color: int = 0
    translatable: bool
    skip_reason: str | None = None
    column: int = 0


class IRChunk(BaseModel):
    """Logical translation unit (single block or cross-column/cross-page stitched blocks)."""

    chunk_id: str
    section_id: str
    block_type: str
    block_ids: list[str]
    source_masked_text: str
    placeholders: list[PlaceholderRecord] = Field(default_factory=list)


class IRSection(BaseModel):
    """Logical paper section grouping chunks for coarse-grained MCP batching."""

    section_id: str
    title: str
    detected_lang: str | None = None
    status: SectionStatus
    skip_reason: str | None = None
    chunk_ids: list[str] = Field(default_factory=list)
    estimated_chars: int = 0


class DocumentIR(BaseModel):
    """Full persisted Intermediate Representation for a translation job."""

    job_id: str
    source_pdf_path: str
    page_count: int
    is_scanned: bool
    engine_used: str
    title: str
    abstract_sample: str
    blocks: list[IRBlock] = Field(default_factory=list)
    sections: list[IRSection] = Field(default_factory=list)
    chunks: list[IRChunk] = Field(default_factory=list)


def save_ir(ir: DocumentIR, path: Path) -> None:
    """Persist DocumentIR JSON cleanly to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(ir.model_dump_json(indent=2), encoding="utf-8")


def load_ir(path: Path) -> DocumentIR:
    """Load persisted DocumentIR from disk."""
    return DocumentIR.model_validate_json(path.read_text(encoding="utf-8"))
