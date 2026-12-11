"""Block-level classification for formulas, code, captions, headers, and references."""

from __future__ import annotations

import re

from agy_translate.translatability.masking import is_math_text

_MONOSPACE_FONT_RE = re.compile(
    r"(Courier|Mono|Consolas|Menlo|Inconsolata|CMTT|SourceCodePro|FiraCode|JetBrainsMono)",
    re.IGNORECASE,
)

_REFERENCE_HEADING_RE = re.compile(
    r"^(?:\d+\.?\s+)?(references|bibliography|works\s+cited|參考文獻|参考文献)\s*:?\s*$",
    re.IGNORECASE,
)

_CAPTION_RE = re.compile(
    r"^(?:Figure|Fig\.|Table|Algorithm|Listing|圖|表)\s*\d+[\s.:：\-]",
    re.IGNORECASE,
)

_ACADEMIC_HEADING_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+\S+|"
    r"Abstract|Introduction|Background|Related\s+Work|Preliminaries|"
    r"Method(?:ology)?|Approach|Architecture|Model|Experiments?|"
    r"Evaluation|Results?|Discussion|Conclusion(?:s)?|Future\s+Work|"
    r"Acknowledgm?ents?|Appendix(?:\s+[A-Z0-9]+)?|References|Bibliography|"
    r"摘要|緒論|前言|研究方法|實驗|結果|討論|結論|參考文獻)$",
    re.IGNORECASE,
)

_DISPLAY_EQ_NUMBER_RE = re.compile(r"\(\d+(?:\.\d+)?\)\s*$")
_CODE_LINE_HINT_RE = re.compile(r"^\s*(def |class |import |from |return |for |if |#include|```)")


def is_monospace_font(font_name: str) -> bool:
    """Return True if font name is a monospace / code typeface."""
    return bool(_MONOSPACE_FONT_RE.search(font_name))


def is_reference_heading(text: str) -> bool:
    """Return True if text is a References / Bibliography section heading."""
    return bool(_REFERENCE_HEADING_RE.match(text.strip()))


def is_caption_text(text: str) -> bool:
    """Return True if text begins with a figure/table/algorithm caption prefix."""
    return bool(_CAPTION_RE.match(text.strip()))


def is_heading_block(
    text: str,
    font_size: float,
    is_bold: bool,
    body_median_size: float,
) -> bool:
    """Heuristically identify section or subsection headings."""
    stripped = text.strip()
    if not stripped or len(stripped) >= 200 or "\n" in stripped and len(stripped) > 120:
        return False
    if body_median_size > 0 and font_size >= 1.15 * body_median_size and len(stripped) < 180:
        return True
    if is_bold and len(stripped) < 120 and _ACADEMIC_HEADING_RE.match(stripped):
        return True
    return bool(re.match(r"^\d+(?:\.\d+)*\s+[A-Z][\w\s:\-]{2,80}$", stripped))


def classify_block(
    *,
    text: str,
    y0: float,
    y1: float,
    page_height: float,
    font_size: float,
    is_bold: bool,
    dominant_font: str,
    body_median_size: float,
    in_table: bool,
    translate_tables: bool,
    all_math_spans: bool,
) -> tuple[str, bool, str | None]:
    """Classify a PDF block into (block_type, translatable, skip_reason)."""
    stripped = text.strip()
    if not stripped:
        return ("empty", False, "empty_block")

    # Page header/footer margins (top 5% or bottom 5% with short running text/page numbers).
    if (
        page_height > 0
        and (y1 <= page_height * 0.055 or y0 >= page_height * 0.945)
        and len(stripped) < 100
    ):
        return ("header_footer", False, "header_footer")

    # Standalone page number.
    if re.fullmatch(r"\d{1,4}", stripped):
        return ("header_footer", False, "page_number")

    if is_monospace_font(dominant_font) or _CODE_LINE_HINT_RE.match(stripped):
        return ("code", False, "code_block")

    if (
        all_math_spans
        or (is_math_text(stripped) and len(stripped) < 160)
        or (_DISPLAY_EQ_NUMBER_RE.search(stripped) and "=" in stripped and len(stripped) < 160)
    ):
        return ("formula", False, "display_formula")

    if in_table:
        if translate_tables:
            return ("table", True, None)
        return ("table", False, "tables_excluded")

    if is_caption_text(stripped):
        return ("caption", True, None)

    if is_heading_block(stripped, font_size, is_bold, body_median_size):
        return ("heading", True, None)

    return ("paragraph", True, None)
