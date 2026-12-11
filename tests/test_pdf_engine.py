"""Integration tests for hybrid PDF inspection, IR extraction, OCR fallback, and rendering."""

from __future__ import annotations

from pathlib import Path

import pymupdf

from agy_translate.pdf_engine.extractor import extract_document_ir, inspect_pdf_file
from agy_translate.pdf_engine.ir import BBox, DocumentIR, IRBlock, IRChunk, IRSection
from agy_translate.pdf_engine.ocr import OCRBlock
from agy_translate.pdf_engine.renderer import apply_cjk_latin_spacing, render_pdf_outputs
from tests.conftest import (
    make_mixed_language_pdf,
    make_scanned_pdf,
    make_single_column_english_pdf,
    make_traditional_chinese_pdf,
    make_two_column_math_pdf,
)


class MockOCRProvider:
    """Deterministic offline OCR provider for scanned-PDF integration tests."""

    last_warning: str | None = None

    def extract_page_blocks(self, page: pymupdf.Page, page_index: int) -> list[OCRBlock]:
        return [
            OCRBlock(
                bbox=BBox(x0=60.0, y0=80.0, x1=520.0, y1=150.0),
                text="Scanned Academic Document. This page is rasterized as an image.",
                confidence=0.98,
            )
        ]


def test_already_target_language_skip_and_force(tmp_path: Path) -> None:
    zh_pdf = make_traditional_chinese_pdf(tmp_path / "chinese_paper.pdf")
    insp = inspect_pdf_file(zh_pdf, target_lang="zh-TW", force_translate=False)
    assert insp.is_scanned is False
    assert insp.detected_primary_lang == "zh-TW"
    assert insp.target_lang_ratio >= 0.85
    assert insp.needs_translation is False
    assert insp.skip_reason is not None

    forced = inspect_pdf_file(zh_pdf, target_lang="zh-TW", force_translate=True)
    assert forced.needs_translation is True


def test_mixed_language_pdf_skips_target_section(tmp_path: Path) -> None:
    mixed_pdf = make_mixed_language_pdf(tmp_path / "mixed.pdf")
    ir = extract_document_ir(
        job_id="job_mixed",
        pdf_path=mixed_pdf,
        target_lang="zh-TW",
        is_scanned=False,
    )
    skipped_target = [s for s in ir.sections if s.skip_reason == "SKIP_ALREADY_TARGET"]
    pending_en = [s for s in ir.sections if s.status == "PENDING"]
    assert len(skipped_target) >= 1
    assert len(pending_en) >= 1


def test_two_column_reading_order_stitching_and_masking(tmp_path: Path) -> None:
    two_col_pdf = make_two_column_math_pdf(tmp_path / "two_col.pdf")
    ir = extract_document_ir(
        job_id="job_twocol",
        pdf_path=two_col_pdf,
        target_lang="zh-TW",
        is_scanned=False,
    )
    # Cross-column paragraph should stitch left-column tail with right-column lowercase start.
    stitched_chunks = [c for c in ir.chunks if len(c.block_ids) >= 2]
    assert stitched_chunks, "Expected cross-column paragraph stitching to merge continuation."
    assert "deep networks" in stitched_chunks[0].source_masked_text

    # References section should be skipped by default.
    ref_sections = [s for s in ir.sections if s.skip_reason == "references_excluded"]
    assert len(ref_sections) == 1

    # Monospace code and standalone display math blocks should be marked non-translatable.
    block_types = {b.block_type for b in ir.blocks}
    assert "code" in block_types
    assert "formula" in block_types


def test_scanned_pdf_detection_and_ocr_overlay_render(tmp_path: Path) -> None:
    scanned_pdf = make_scanned_pdf(tmp_path / "scanned.pdf")
    insp = inspect_pdf_file(scanned_pdf, target_lang="zh-TW")
    assert insp.is_scanned is True
    assert insp.recommended_engine == "babeldoc_ocr_fallback"
    assert insp.needs_translation is True
    assert len(insp.warnings) >= 1

    ir = extract_document_ir(
        job_id="job_scanned",
        pdf_path=scanned_pdf,
        target_lang="zh-TW",
        is_scanned=True,
        ocr_provider=MockOCRProvider(),
    )
    assert len(ir.chunks) == 1
    chunk_id = ir.chunks[0].chunk_id
    outputs, stats = render_pdf_outputs(
        ir=ir,
        chunk_translations={chunk_id: ("translate", "掃描版學術文件，此頁已透過 OCR 回填。")},
        target_lang="zh-TW",
        output_mode="both",
        output_dir=tmp_path / "out",
    )
    assert Path(outputs["mono_pdf"]).is_file()
    assert Path(outputs["bilingual_pdf"]).is_file()
    assert stats.engine_used == "ocr_fallback"

    with pymupdf.open(outputs["mono_pdf"]) as rendered:
        assert "掃描版學術文件" in rendered[0].get_text()


def test_render_adaptive_scaling_and_cjk_spacing(tmp_path: Path) -> None:
    assert apply_cjk_latin_spacing("使用Transformer模型與https://example.org/a測試") == (
        "使用 Transformer 模型與https://example.org/a測試"
    )

    src_pdf = make_single_column_english_pdf(tmp_path / "single.pdf")
    # Build an IR block with an intentionally tight vertical bbox to force overflow scaling.
    tight_ir = DocumentIR(
        job_id="job_tight",
        source_pdf_path=str(src_pdf),
        page_count=1,
        is_scanned=False,
        engine_used="pymupdf_native",
        title="Test",
        abstract_sample="Test",
        blocks=[
            IRBlock(
                block_id="blk_tight",
                page_index=0,
                bbox=BBox(x0=60, y0=135, x1=260, y1=165),
                block_type="paragraph",
                raw_text="Short text.",
                masked_text="Short text.",
                placeholders=[],
                font_size=12.0,
                is_bold=False,
                is_serif=False,
                color=0,
                translatable=True,
            )
        ],
        sections=[
            IRSection(
                section_id="sec_00",
                title="Abstract",
                detected_lang="en",
                status="TRANSLATED",
                skip_reason=None,
                chunk_ids=["chk_tight"],
                estimated_chars=120,
            )
        ],
        chunks=[
            IRChunk(
                chunk_id="chk_tight",
                section_id="sec_00",
                block_type="paragraph",
                block_ids=["blk_tight"],
                source_masked_text="Short text.",
                placeholders=[],
            )
        ],
    )
    long_cjk = (
        "這是一段刻意寫得很長的繁體中文翻譯文字，用來驗證當段落文字超過原始區塊高度時，"
        "自適應排版引擎會逐步縮小字級以維持版面不重疊。"
    )
    outputs, stats = render_pdf_outputs(
        ir=tight_ir,
        chunk_translations={"chk_tight": ("translate", long_cjk)},
        target_lang="zh-TW",
        output_mode="bilingual",
        output_dir=tmp_path / "out_bi",
    )
    assert stats.overflow_scaled_paragraphs == 1
    bi_path = Path(outputs["bilingual_pdf"])
    assert bi_path.is_file()
    with pymupdf.open(bi_path) as bi_doc:
        # 2-up bilingual page is roughly 2x original width.
        assert bi_doc[0].rect.width > 1000


def test_ieee_dropcap_ligatures_captions_and_page_filter(tmp_path: Path) -> None:
    pdf_path = tmp_path / "ieee_multi.pdf"
    doc = pymupdf.open()
    p0 = doc.new_page(width=595, height=842)
    p0.insert_htmlbox(
        pymupdf.Rect(50, 55, 545, 95),
        "<p>Resource-Ef\ufb01cient Systems</p>",
        css="p { font-family: sans-serif; font-size: 18pt; }",
    )
    p0.insert_textbox(
        pymupdf.Rect(45, 140, 280, 165),
        "I. INTRODUCTION",
        fontsize=10,
        fontname="helv",
    )
    p0.insert_textbox(
        pymupdf.Rect(45, 168, 80, 215),
        "L",
        fontsize=28,
        fontname="helv",
    )
    p0.insert_htmlbox(
        pymupdf.Rect(82, 168, 280, 235),
        "<p>ARGE models require ef\ufb01cient memory scheduling across distributed servers.</p>",
        css="p { font-family: sans-serif; font-size: 10pt; }",
    )
    p0.insert_textbox(
        pymupdf.Rect(45, 250, 280, 285),
        "Fig. 1. Architecture overview of the scheduler.",
        fontsize=9,
        fontname="helv",
    )
    p1 = doc.new_page(width=595, height=842)
    p1.insert_textbox(
        pymupdf.Rect(45, 80, 540, 160),
        "II. EVALUATION\nPage two results should be skipped when pages='1' is selected.",
        fontsize=10,
        fontname="helv",
    )
    doc.save(pdf_path)
    doc.close()

    ir = extract_document_ir(
        job_id="job_ieee",
        pdf_path=pdf_path,
        target_lang="zh-TW",
        is_scanned=False,
        translate_captions=False,
        pages="1",
    )
    assert "Resource-Efficient Systems" in ir.title
    assert any("LARGE models require efficient" in c.source_masked_text for c in ir.chunks)
    captions = [b for b in ir.blocks if b.block_type == "caption"]
    assert captions and captions[0].skip_reason == "captions_excluded"
    page1_blocks = [b for b in ir.blocks if b.page_index == 1]
    assert page1_blocks and all(not b.translatable for b in page1_blocks)
