"""Local MCP stdio server exposing the 5 deterministic agy-translate tools."""

from __future__ import annotations

import contextlib
import logging
import sys
from typing import Any

import pymupdf
from mcp.server.mcpserver import MCPServer

from agy_translate.config import AppConfig
from agy_translate.mcp_server.tools import TranslationService
from agy_translate.models import ChunkTranslationItem, OutputMode

# Keep stdio strictly reserved for JSON-RPC by suppressing MuPDF C-level chatter.
pymupdf.TOOLS.mupdf_display_errors(False)
pymupdf.TOOLS.mupdf_display_warnings(False)

# Strict stdout hygiene: all MCP server logs go strictly to stderr.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stderr,
    force=True,
)
logger = logging.getLogger("agy_translate.mcp_server")

mcp = MCPServer("agy-translate")

_service: TranslationService | None = None


def _get_service() -> TranslationService:
    global _service
    if _service is None:
        _service = TranslationService(AppConfig())
    return _service


@mcp.tool()
def inspect_pdf(
    pdf_path: str,
    target_lang: str = "zh-TW",
    force_translate: bool = False,
    translate_references: bool = False,
    translate_tables: bool = True,
    translate_captions: bool = True,
    pages: str | None = None,
) -> dict[str, Any]:
    """Perform fast pre-flight inspection on a local PDF for scanned status and translatability."""
    with contextlib.redirect_stdout(sys.stderr):
        result = _get_service().inspect_pdf(
            pdf_path=pdf_path,
            target_lang=target_lang,
            force_translate=force_translate,
            translate_references=translate_references,
            translate_tables=translate_tables,
            translate_captions=translate_captions,
            pages=pages,
        )
        return result.model_dump(mode="json")


@mcp.tool()
def extract_ir_and_outline(job_id: str) -> dict[str, Any]:
    """Extract layout IR, mask non-translatable elements, and return a compact section outline."""
    with contextlib.redirect_stdout(sys.stderr):
        result = _get_service().extract_ir_and_outline(job_id=job_id)
        return result.model_dump(mode="json")


@mcp.tool()
def get_section_chunks(job_id: str, section_id: str) -> dict[str, Any]:
    """Fetch uncached placeholder-masked chunks and active glossary for a specific section."""
    with contextlib.redirect_stdout(sys.stderr):
        result = _get_service().get_section_chunks(job_id=job_id, section_id=section_id)
        return result.model_dump(mode="json")


@mcp.tool()
def save_translated_section(
    job_id: str,
    section_id: str,
    translations: list[ChunkTranslationItem],
    glossary_updates: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Validate {vN} placeholder integrity and atomically persist translations for a section."""
    with contextlib.redirect_stdout(sys.stderr):
        result = _get_service().save_translated_section(
            job_id=job_id,
            section_id=section_id,
            translations=translations,
            glossary_updates=glossary_updates,
        )
        return result.model_dump(mode="json")


@mcp.tool()
def render_translated_pdf(
    job_id: str,
    output_mode: OutputMode = "bilingual",
    output_dir: str | None = None,
) -> dict[str, Any]:
    """Reconstruct the translated mono and/or bilingual PDF from persisted IR and translations."""
    with contextlib.redirect_stdout(sys.stderr):
        result = _get_service().render_translated_pdf(
            job_id=job_id,
            output_mode=output_mode,
            output_dir=output_dir,
        )
        return result.model_dump(mode="json")


def main() -> None:
    """Run the agy-translate MCP server over stdio."""
    logger.info("Starting agy-translate MCP stdio server")
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
