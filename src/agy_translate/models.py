"""Shared Pydantic v2 models for MCP tools, storage, and Web/CLI views."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

OutputMode = Literal["mono", "bilingual", "both"]
SectionStatus = Literal["PENDING", "SKIPPED", "TRANSLATED", "FAILED"]
ChunkAction = Literal["translate", "keep_original"]
JobStatus = Literal[
    "INSPECTED",
    "EXTRACTED",
    "IN_PROGRESS",
    "COMPLETED",
    "SKIPPED",
    "FAILED",
    "RATE_LIMITED",
    "CANCELLED",
]


class InspectPdfInput(BaseModel):
    """Input schema for inspect_pdf MCP tool."""

    pdf_path: str = Field(..., description="Absolute path to the local PDF file.")
    target_lang: str = Field(default="zh-TW", description="Target language code (e.g. zh-TW).")
    force_translate: bool = Field(
        default=False,
        description="Translate even if document is predominantly in target_lang.",
    )
    translate_references: bool = Field(
        default=False,
        description="Whether to translate References/Bibliography sections.",
    )
    translate_tables: bool = Field(
        default=True,
        description="Whether to translate text inside detected tables.",
    )
    translate_captions: bool = Field(
        default=True,
        description="Whether to translate figure/table/algorithm captions.",
    )
    pages: str | None = Field(
        default=None,
        description="Optional 1-based page selection range (e.g. '1-3,5').",
    )


class InspectPdfOutput(BaseModel):
    """Output schema for inspect_pdf MCP tool."""

    job_id: str
    page_count: int
    is_scanned: bool
    recommended_engine: str
    detected_primary_lang: str | None
    target_lang_ratio: float
    needs_translation: bool
    skip_reason: str | None = None
    warnings: list[str] = Field(default_factory=list)


class ExtractIrInput(BaseModel):
    """Input schema for extract_ir_and_outline MCP tool."""

    job_id: str


class SectionSummary(BaseModel):
    """Compact section metadata returned in extract_ir_and_outline."""

    section_id: str
    title: str
    detected_lang: str | None = None
    status: SectionStatus
    skip_reason: str | None = None
    chunk_count: int
    estimated_chars: int


class ExtractIrOutput(BaseModel):
    """Output schema for extract_ir_and_outline MCP tool."""

    job_id: str
    title: str
    abstract_sample: str
    sections: list[SectionSummary]


class GetSectionChunksInput(BaseModel):
    """Input schema for get_section_chunks MCP tool."""

    job_id: str
    section_id: str


class ChunkPayload(BaseModel):
    """Single masked chunk payload served to agy."""

    chunk_id: str
    block_type: str
    source_text: str
    placeholders: list[str] = Field(default_factory=list)


class GetSectionChunksOutput(BaseModel):
    """Output schema for get_section_chunks MCP tool."""

    job_id: str
    section_id: str
    glossary: dict[str, str] = Field(default_factory=dict)
    chunks: list[ChunkPayload] = Field(default_factory=list)
    cached_chunk_ids: list[str] = Field(default_factory=list)


class ChunkTranslationItem(BaseModel):
    """Single chunk translation decision submitted by agy."""

    chunk_id: str
    action: ChunkAction
    translated_text: str = ""


class SaveTranslatedSectionInput(BaseModel):
    """Input schema for save_translated_section MCP tool."""

    job_id: str
    section_id: str
    glossary_updates: dict[str, str] = Field(default_factory=dict)
    translations: list[ChunkTranslationItem] = Field(default_factory=list)


class PlaceholderMismatchDetail(BaseModel):
    """Diagnostic details for a placeholder or chunk accounting validation error."""

    chunk_id: str
    reason: str
    missing: list[str] = Field(default_factory=list)
    extra: list[str] = Field(default_factory=list)
    malformed: list[str] = Field(default_factory=list)


class SaveTranslatedSectionOutput(BaseModel):
    """Output schema for save_translated_section MCP tool."""

    status: Literal["saved", "validation_error"]
    section_id: str
    remaining_pending_sections: list[str] = Field(default_factory=list)
    errors: list[PlaceholderMismatchDetail] = Field(default_factory=list)


class RenderTranslatedPdfInput(BaseModel):
    """Input schema for render_translated_pdf MCP tool."""

    job_id: str
    output_mode: OutputMode = "bilingual"
    output_dir: str | None = None


class RenderStats(BaseModel):
    """Summary statistics from PDF reconstruction."""

    total_sections: int
    translated_sections: int
    skipped_sections: int
    overflow_scaled_paragraphs: int
    engine_used: str


class RenderTranslatedPdfOutput(BaseModel):
    """Output schema for render_translated_pdf MCP tool."""

    status: Literal["completed"]
    job_id: str
    outputs: dict[str, str] = Field(default_factory=dict)
    stats: RenderStats


class JobTelemetry(BaseModel):
    """Persisted runtime telemetry captured from `agy` stream-json events."""

    conversation_id: str | None = None
    model: str | None = None
    effort: str | None = None
    current_stage: str | None = None
    active_section_id: str | None = None
    tool_calls_count: int = 0
    duration_seconds: float | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    cache_read_tokens: int = 0
    total_tokens: int = 0


class SectionChunkDetail(BaseModel):
    """Detailed source and translated view for one chunk inside a section."""

    chunk_id: str
    block_type: str
    source_masked_text: str
    placeholders: list[str] = Field(default_factory=list)
    action: str | None = None
    translated_text: str | None = None
    from_cache: bool = False


class JobRecord(BaseModel):
    """Persisted job metadata record."""

    job_id: str
    source_pdf_path: str
    source_sha256: str
    target_lang: str
    output_mode: OutputMode
    is_scanned: bool
    force_translate: bool
    translate_references: bool
    translate_tables: bool
    translate_captions: bool = True
    pages: str | None = None
    page_count: int
    recommended_engine: str
    detected_primary_lang: str | None = None
    target_lang_ratio: float
    needs_translation: bool
    skip_reason: str | None = None
    warnings: list[str] = Field(default_factory=list)
    title: str | None = None
    abstract_sample: str | None = None
    status: JobStatus
    outputs: dict[str, str] = Field(default_factory=dict)
    stats: RenderStats | None = None
    telemetry: JobTelemetry = Field(default_factory=JobTelemetry)
    error_message: str | None = None
    created_at: str
    updated_at: str


class JobDetailResponse(BaseModel):
    """Rich job status response for CLI status and Web UI."""

    job: JobRecord
    sections: list[SectionSummary] = Field(default_factory=list)
    glossary: dict[str, str] = Field(default_factory=dict)
    total_chunks: int = 0
    completed_chunks: int = 0
