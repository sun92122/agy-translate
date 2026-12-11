"""Tests for Tier-1 language detection and Tier-2 placeholder masking/validation."""

from __future__ import annotations

from agy_translate.pdf_engine.ir import BBox, SpanInfo
from agy_translate.translatability.classifier import (
    classify_block,
    is_monospace_font,
    is_reference_heading,
)
from agy_translate.translatability.language import (
    analyze_language_distribution,
    detect_chinese_script,
    detect_segment_language,
    langs_match,
    normalize_lang_code,
)
from agy_translate.translatability.masking import (
    mask_inline_patterns,
    mask_spans,
    unmask_text,
    validate_placeholders,
)


def test_chinese_script_disambiguation() -> None:
    trad = "本研究探討神經網路與數學公式在繁體中文翻譯系統中的保留機制。"
    simp = "本研究探讨神经网络与数学公式在简体中文翻译系统中的保留机制。"
    assert detect_chinese_script(trad) == "zh-TW"
    assert detect_chinese_script(simp) == "zh-CN"
    assert langs_match("zh-TW", "zh-TW") is True
    assert langs_match("zh-CN", "zh-TW") is False
    assert normalize_lang_code("zh_hant") == "zh-TW"
    assert normalize_lang_code("zh-hans") == "zh-CN"


def test_language_distribution_skips_placeholders_and_detects_english() -> None:
    segments = [
        "We propose a novel transformer architecture {v0} for efficient sequence modeling.",
        "Experiments across multiple benchmarks demonstrate substantial speedups {v1}.",
    ]
    analysis = analyze_language_distribution(segments, target_lang="zh-TW")
    assert analysis.primary_lang == "en"
    assert analysis.target_lang_ratio == 0.0
    assert detect_segment_language("12345 {v0} {v1}") is None


def test_mask_spans_and_inline_patterns_roundtrip() -> None:
    spans = [
        SpanInfo(
            text="We compute ",
            font_name="Helvetica",
            font_size=10.0,
            flags=0,
            color=0,
            bbox=BBox(x0=0, y0=0, x1=50, y1=10),
        ),
        SpanInfo(
            text="α",
            font_name="CMMI10",
            font_size=10.0,
            flags=0,
            color=0,
            bbox=BBox(x0=50, y0=0, x1=60, y1=10),
        ),
        SpanInfo(
            text="i",
            font_name="Helvetica",
            font_size=6.5,
            flags=0,
            color=0,
            bbox=BBox(x0=60, y0=2, x1=64, y1=8),
        ),
        SpanInfo(
            text=" using $QK^T$ in [1, 2] via https://example.org/paper and `foo()`.",
            font_name="Helvetica",
            font_size=10.0,
            flags=0,
            color=0,
            bbox=BBox(x0=65, y0=0, x1=250, y1=10),
        ),
    ]
    span_masked, phs = mask_spans(spans, line_median_size=10.0)
    result = mask_inline_patterns(span_masked, phs)

    assert "{v0}" in result.masked_text
    assert len(result.placeholders) == 5
    restored = unmask_text(result.masked_text, result.placeholders)
    assert "αi" in restored
    assert "$QK^T$" in restored
    assert "[1, 2]" in restored
    assert "https://example.org/paper" in restored
    assert "`foo()`" in restored


def test_validate_placeholders_detects_missing_extra_and_malformed() -> None:
    expected = ["{v0}", "{v1}"]
    assert validate_placeholders(expected, "這是 {v0} 與 {v1} 的結果。") is None

    missing = validate_placeholders(expected, "只保留了 {v0}")
    assert missing is not None
    assert missing.missing == ["{v1}"]

    extra = validate_placeholders(expected, "多了一個 {v0} {v1} {v0}")
    assert extra is not None
    assert extra.extra == ["{v0}"]

    malformed = validate_placeholders(["{v0}"], "全形括號 ｛v0｝ 不合法")
    assert malformed is not None
    assert malformed.malformed == ["｛v0｝"]


def test_classifier_rules() -> None:
    assert is_monospace_font("CourierNewPSMT") is True
    assert is_reference_heading("6. References") is True

    btype, translatable, skip = classify_block(
        text="def forward(x): return x",
        y0=200,
        y1=230,
        page_height=842,
        font_size=9.5,
        is_bold=False,
        dominant_font="Courier",
        body_median_size=10.0,
        in_table=False,
        translate_tables=True,
        all_math_spans=False,
    )
    assert (btype, translatable, skip) == ("code", False, "code_block")

    tbl_type, tbl_trans, tbl_skip = classify_block(
        text="Accuracy 94.2%",
        y0=300,
        y1=320,
        page_height=842,
        font_size=9.5,
        is_bold=False,
        dominant_font="Helvetica",
        body_median_size=10.0,
        in_table=True,
        translate_tables=False,
        all_math_spans=False,
    )
    assert (tbl_type, tbl_trans, tbl_skip) == ("table", False, "tables_excluded")
