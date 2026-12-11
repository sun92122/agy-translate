"""Shared pytest fixtures and synthetic academic PDF generators."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from agy_translate.config import AppConfig


@pytest.fixture
def tmp_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AppConfig:
    """Isolated AppConfig storing state.db and jobs inside tmp_path."""
    state_dir = tmp_path / ".agy-translate"
    monkeypatch.setenv("AGY_TRANSLATE_HOME", str(state_dir))
    cfg = AppConfig(state_dir=state_dir)
    cfg.ensure_dirs()
    return cfg


def make_single_column_english_pdf(path: Path) -> Path:
    """Create a realistic single-column English academic paper PDF."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)

    page.insert_textbox(
        pymupdf.Rect(60, 50, 535, 95),
        "Efficient Neural Sequence Transduction with Sparse Attention",
        fontsize=17,
        fontname="helv",
    )
    page.insert_textbox(
        pymupdf.Rect(60, 105, 535, 130),
        "Abstract",
        fontsize=13,
        fontname="hebo",
    )
    page.insert_textbox(
        pymupdf.Rect(60, 135, 535, 225),
        "Modern sequence transduction models rely heavily on self-attention mechanisms. "
        "We propose a sparse attention variant that reduces time complexity from O(n^2) "
        "while maintaining strong accuracy across translation benchmarks [1, 2].",
        fontsize=10.5,
        fontname="helv",
    )
    page.insert_textbox(
        pymupdf.Rect(60, 235, 535, 260),
        "1 Introduction",
        fontsize=13,
        fontname="hebo",
    )
    page.insert_textbox(
        pymupdf.Rect(60, 265, 535, 365),
        "Recurrent architectures process tokens sequentially, which prevents parallelization "
        "within training examples. Recent work demonstrates that pure attention networks "
        "achieve superior throughput. Our reference implementation is available at "
        "https://example.org/sparse-attention for reproducibility.",
        fontsize=10.5,
        fontname="helv",
    )
    page.insert_textbox(
        pymupdf.Rect(60, 375, 535, 400),
        "2 Methodology",
        fontsize=13,
        fontname="hebo",
    )
    page.insert_textbox(
        pymupdf.Rect(60, 405, 535, 495),
        "Given input queries and keys, the attention weights are computed using scaled dot "
        "products $QK^T / \\sqrt{d_k}$. We evaluate all models on standard benchmarks [3].",
        fontsize=10.5,
        fontname="helv",
    )
    page.insert_textbox(
        pymupdf.Rect(60, 510, 535, 535),
        "References",
        fontsize=13,
        fontname="hebo",
    )
    page.insert_textbox(
        pymupdf.Rect(60, 540, 535, 610),
        "[1] Vaswani et al. Attention Is All You Need. NeurIPS 2017.\n"
        "[2] Devlin et al. BERT: Pre-training of Deep Bidirectional Transformers. NAACL 2019.",
        fontsize=9.5,
        fontname="helv",
    )

    doc.save(path)
    doc.close()
    return path


def make_two_column_math_pdf(path: Path) -> Path:
    """Create a two-column PDF with cross-column continuation, math symbols, and code."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)

    page.insert_textbox(
        pymupdf.Rect(45, 45, 550, 85),
        "Two-Column Transformer Scaling Analysis",
        fontsize=16,
        fontname="hebo",
    )
    page.insert_textbox(
        pymupdf.Rect(45, 100, 285, 125),
        "1 Introduction",
        fontsize=12.5,
        fontname="hebo",
    )
    # Left column ends mid-sentence to test cross-column paragraph stitching.
    page.insert_textbox(
        pymupdf.Rect(45, 130, 285, 240),
        "Language models scale predictably with compute and dataset size across multiple "
        "architectures. In particular, when evaluating validation loss L(N), we observe that "
        "scaling laws hold even when training",
        fontsize=10,
        fontname="helv",
    )
    # Code block in left column using Courier monospace font.
    page.insert_textbox(
        pymupdf.Rect(45, 255, 285, 315),
        "def attention(q, k, v):\n    return softmax(q @ k.T) @ v",
        fontsize=9,
        fontname="cour",
    )
    # Standalone display math line in left column.
    page.insert_textbox(
        pymupdf.Rect(45, 330, 285, 360),
        "L(N) = (N_c / N)^alpha  (1)",
        fontsize=10,
        fontname="helv",
    )
    # Right column continues the left-column sentence in lowercase.
    page.insert_textbox(
        pymupdf.Rect(310, 100, 550, 210),
        "deep networks with constrained memory budgets and sparse routing layers [4]. "
        "These empirical findings guide practical hyperparameter selection.",
        fontsize=10,
        fontname="helv",
    )
    page.insert_textbox(
        pymupdf.Rect(310, 225, 550, 250),
        "References",
        fontsize=12.5,
        fontname="hebo",
    )
    page.insert_textbox(
        pymupdf.Rect(310, 255, 550, 320),
        "[4] Kaplan et al. Scaling Laws for Neural Language Models. 2020.",
        fontsize=9.5,
        fontname="helv",
    )

    doc.save(path)
    doc.close()
    return path


def make_scanned_pdf(path: Path) -> Path:
    """Create an image-only scanned PDF with zero selectable text layer."""
    tmp_doc = pymupdf.open()
    tmp_page = tmp_doc.new_page(width=595, height=842)
    tmp_page.insert_textbox(
        pymupdf.Rect(60, 80, 535, 160),
        "Scanned Academic Document\nThis page is rasterized as an image.",
        fontsize=16,
        fontname="helv",
    )
    pix = tmp_page.get_pixmap(dpi=120)
    img_bytes = pix.tobytes("png")
    tmp_doc.close()

    scanned = pymupdf.open()
    out_page = scanned.new_page(width=595, height=842)
    out_page.insert_image(out_page.rect, stream=img_bytes)
    scanned.save(path)
    scanned.close()
    return path


def make_traditional_chinese_pdf(path: Path) -> Path:
    """Create a PDF predominantly written in Traditional Chinese (zh-TW)."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    html_content = """
    <h2>深度學習模型在學術文件翻譯中的應用研究</h2>
    <p>近年來，神經機器翻譯與大型語言模型在自然語言處理領域取得了顯著的進展。然而，針對包含雙欄排版、數學公式與專有名詞的學術論文，如何在翻譯過程中完整保留原始版面配置與結構資訊，仍然是一項極具挑戰性的任務。</p>
    <p>本研究提出一套結合中間表示層與領域術語詞彙表的自動翻譯系統，能夠在無需人工重新排版的情況下，產出高品質的繁體中文單語與雙語對照學術文件。</p>
    """
    page.insert_htmlbox(
        pymupdf.Rect(60, 60, 535, 500),
        html_content,
        css="body { font-family: sans-serif; font-size: 11pt; line-height: 1.4; }",
    )
    doc.subset_fonts()
    doc.save(path)
    doc.close()
    return path


def make_mixed_language_pdf(path: Path) -> Path:
    """Create a mixed-language PDF: Traditional Chinese Abstract + English body sections."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_htmlbox(
        pymupdf.Rect(60, 50, 535, 85),
        "<h3>摘要</h3>",
        css="body { font-family: sans-serif; font-size: 13pt; }",
    )
    page.insert_htmlbox(
        pymupdf.Rect(60, 90, 535, 200),
        "<p>本研究探討大型語言模型於多語言學術論文翻譯中的版面保留與術語一致性問題。透過雙層可譯性判定與佔位符保護機制，系統能夠有效降低翻譯成本並維持公式完整性。</p>",
        css="body { font-family: sans-serif; font-size: 10.5pt; line-height: 1.35; }",
    )
    page.insert_textbox(
        pymupdf.Rect(60, 220, 535, 250),
        "1 Introduction",
        fontsize=13,
        fontname="hebo",
    )
    page.insert_textbox(
        pymupdf.Rect(60, 255, 535, 380),
        "Academic papers frequently mix bilingual abstracts with English technical exposition. "
        "Our pipeline detects that the abstract is already written in Traditional Chinese and "
        "automatically skips translating it while translating the English sections accurately.",
        fontsize=10.5,
        fontname="helv",
    )
    doc.subset_fonts()
    doc.save(path)
    doc.close()
    return path
