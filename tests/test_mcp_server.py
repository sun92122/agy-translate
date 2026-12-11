"""End-to-end tests for the 5 MCP tools, placeholder validation, cache, and stdio hygiene."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from agy_translate.config import AppConfig
from agy_translate.mcp_server.tools import TranslationService
from agy_translate.models import ChunkTranslationItem
from tests.conftest import make_single_column_english_pdf, make_traditional_chinese_pdf


def test_full_five_tool_mcp_workflow_and_placeholder_self_correction(
    tmp_config: AppConfig,
    tmp_path: Path,
) -> None:
    pdf_path = make_single_column_english_pdf(tmp_path / "paper.pdf")
    service = TranslationService(tmp_config)

    # 1. inspect_pdf
    insp = service.inspect_pdf(pdf_path=str(pdf_path), target_lang="zh-TW")
    assert insp.needs_translation is True
    assert insp.detected_primary_lang == "en"

    # 2. extract_ir_and_outline
    outline = service.extract_ir_and_outline(insp.job_id)
    assert "Sparse Attention" in outline.title
    pending_secs = [s for s in outline.sections if s.status == "PENDING"]
    skipped_refs = [s for s in outline.sections if s.skip_reason == "references_excluded"]
    assert len(pending_secs) >= 2
    assert len(skipped_refs) == 1

    # 3. get_section_chunks & 4. save_translated_section (including validation_error rejection)
    first_sec = pending_secs[0]
    chunks_out = service.get_section_chunks(insp.job_id, first_sec.section_id)
    assert len(chunks_out.chunks) >= 1

    # Intentionally break placeholder in a chunk that has placeholders (or omit a chunk).
    target_chk = next((c for c in chunks_out.chunks if c.placeholders), chunks_out.chunks[0])
    if target_chk.placeholders:
        bad_translations = [
            ChunkTranslationItem(
                chunk_id=chk.chunk_id,
                action="translate",
                translated_text="漏掉佔位符的錯誤翻譯"
                if chk.chunk_id == target_chk.chunk_id
                else f"翻譯 {' '.join(chk.placeholders)}",
            )
            for chk in chunks_out.chunks
        ]
    else:
        bad_translations = []  # Missing chunks error

    rejected = service.save_translated_section(
        job_id=insp.job_id,
        section_id=first_sec.section_id,
        translations=bad_translations,
        glossary_updates={"Sparse Attention": "稀疏注意力"},
    )
    assert rejected.status == "validation_error"
    assert len(rejected.errors) >= 1
    # Ensure failed write rolled back glossary too.
    assert service.repo.get_glossary(insp.job_id) == {}

    # Retry all pending sections with valid placeholder preservation.
    for sec in pending_secs:
        sec_chunks = service.get_section_chunks(insp.job_id, sec.section_id)
        valid_items = [
            ChunkTranslationItem(
                chunk_id=c.chunk_id,
                action="translate",
                translated_text=f"繁體中文翻譯內容 {' '.join(c.placeholders)}".strip(),
            )
            for c in sec_chunks.chunks
        ]
        saved = service.save_translated_section(
            job_id=insp.job_id,
            section_id=sec.section_id,
            translations=valid_items,
            glossary_updates={"Sparse Attention": "稀疏注意力"},
        )
        assert saved.status == "saved"

    # Re-calling extract_ir_and_outline preserves TRANSLATED state for resumption.
    resumed_outline = service.extract_ir_and_outline(insp.job_id)
    assert all(s.status in ("TRANSLATED", "SKIPPED") for s in resumed_outline.sections)

    # 5. render_translated_pdf
    rendered = service.render_translated_pdf(
        job_id=insp.job_id,
        output_mode="both",
        output_dir=str(tmp_path / "rendered"),
    )
    assert rendered.status == "completed"
    assert Path(rendered.outputs["mono_pdf"]).is_file()
    assert Path(rendered.outputs["bilingual_pdf"]).is_file()
    assert rendered.stats.translated_sections == len(pending_secs)


def test_inspect_pdf_skips_already_target_language(
    tmp_config: AppConfig,
    tmp_path: Path,
) -> None:
    zh_pdf = make_traditional_chinese_pdf(tmp_path / "zh_paper.pdf")
    service = TranslationService(tmp_config)
    insp = service.inspect_pdf(pdf_path=str(zh_pdf), target_lang="zh-TW")
    assert insp.needs_translation is False
    assert insp.skip_reason is not None


def test_translation_cache_hits_on_identical_pdf_job(
    tmp_config: AppConfig,
    tmp_path: Path,
) -> None:
    pdf_path = make_single_column_english_pdf(tmp_path / "cached.pdf")
    service = TranslationService(tmp_config)

    job1 = service.inspect_pdf(pdf_path=str(pdf_path), target_lang="zh-TW")
    out1 = service.extract_ir_and_outline(job1.job_id)
    sec0 = next(s for s in out1.sections if s.status == "PENDING")
    chks1 = service.get_section_chunks(job1.job_id, sec0.section_id)
    service.save_translated_section(
        job_id=job1.job_id,
        section_id=sec0.section_id,
        translations=[
            ChunkTranslationItem(
                chunk_id=c.chunk_id,
                action="translate",
                translated_text=f"快取翻譯 {' '.join(c.placeholders)}".strip(),
            )
            for c in chks1.chunks
        ],
    )

    job2 = service.inspect_pdf(pdf_path=str(pdf_path), target_lang="zh-TW")
    out2 = service.extract_ir_and_outline(job2.job_id)
    sec0_2 = next(s for s in out2.sections if s.status == "PENDING")
    chks2 = service.get_section_chunks(job2.job_id, sec0_2.section_id)
    assert chks2.chunks == []
    assert len(chks2.cached_chunk_ids) == len(chks1.chunks)


def test_mcp_stdio_server_has_zero_stdout_pollution(tmp_path: Path) -> None:
    """Spawn the real MCP stdio server and verify initialize handshake produces valid JSON-RPC."""
    env = dict(os.environ)
    env["AGY_TRANSLATE_HOME"] = str(tmp_path / ".agy-translate")
    init_msg = (
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest", "version": "0.1"},
                },
            }
        )
        + "\n"
    )
    proc = subprocess.run(
        [sys.executable, "-m", "agy_translate.mcp_server.server"],
        input=init_msg,
        capture_output=True,
        text=True,
        timeout=15,
        env=env,
        check=False,
    )
    stdout_lines = [line for line in proc.stdout.splitlines() if line.strip()]
    assert len(stdout_lines) >= 1
    for line in stdout_lines:
        parsed = json.loads(line)
        assert parsed["jsonrpc"] == "2.0"
    assert "Starting agy-translate MCP stdio server" in proc.stderr
