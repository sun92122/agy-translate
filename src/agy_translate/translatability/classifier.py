"""Block-level classification for formulas, code, captions, headers, and references."""

from __future__ import annotations

import re

from agy_translate.translatability.masking import is_math_text

_MONOSPACE_FONT_RE = re.compile(
    r"(Courier|Mono|Consolas|Menlo|Inconsolata|CMTT|SourceCodePro|FiraCode|JetBrainsMono)",
    re.IGNORECASE,
)

_REFERENCE_HEADING_RE = re.compile(
    r"^(?:(?:[IVX]{1,6}|\d+)\.?\s+)?(references|bibliography|works\s+cited|參考文獻|参考文献)\s*:?\s*$",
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

_IEEE_ROMAN_HEADING_RE = re.compile(r"^[IVX]{1,6}\.\s+[A-Z][A-Z0-9\s,&:\-/()]{2,90}$")
_IEEE_LETTER_SUBHEADING_RE = re.compile(r"^[A-Z]\.\s+[A-Z][\w\s,&:\-/()]{2,85}$")
_NUMBERED_SUBHEADING_RE = re.compile(r"^\d+(?:\.\d+)*\.?\s+[A-Z][\w\s,&:\-/()]{2,90}$")
_MATH_OP_RE = re.compile(r"[=≤≥≈≠∑∫∏∈∉∀∃√−]")
_IEEE_BOILERPLATE_RE = re.compile(
    r"^(?:Authorized licensed use limited to:|"
    r"\d{4}-\d{4}\s*(?:/\s*\$\s*[\d.]+)?\s*©|"
    r"IEEE TRANSACTIONS ON\b|"
    r"Contents lists available at\b|"
    r"journal homepage:\s*www\.)",
    re.IGNORECASE,
)

_DISPLAY_EQ_NUMBER_RE = re.compile(r"\(\d+(?:\.\d+)?\)\s*$")
_CODE_LINE_HINT_RE = re.compile(r"^\s*(def |class |import |from |return |for |if |#include|```)")

_LIGATURES = {
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\ufb05": "st",
    "\ufb06": "st",
}


def normalize_ligatures(text: str) -> str:
    """Replace common Unicode PDF ligatures with standard ASCII letter sequences."""
    for lig, replacement in _LIGATURES.items():
        if lig in text:
            text = text.replace(lig, replacement)
    return text


def _collapse_letter_spaced(text: str) -> str:
    """Collapse Elsevier-style spaced headings like 'a b s t r a c t' -> 'abstract'."""
    stripped = text.strip()
    tokens = stripped.split()
    if len(tokens) >= 4 and all(len(tok) == 1 and tok.isalpha() for tok in tokens):
        return "".join(tokens)
    return stripped


def is_monospace_font(font_name: str) -> bool:
    """Return True if font name is a monospace / code typeface."""
    return bool(_MONOSPACE_FONT_RE.search(font_name))


def is_reference_heading(text: str) -> bool:
    """Return True if text is a References / Bibliography section heading."""
    collapsed = _collapse_letter_spaced(normalize_ligatures(text))
    return bool(_REFERENCE_HEADING_RE.match(collapsed))


def is_caption_text(text: str) -> bool:
    """Return True if text begins with a figure/table/algorithm caption prefix."""
    return bool(_CAPTION_RE.match(text.strip()))


def is_heading_block(
    text: str,
    font_size: float,
    is_bold: bool,
    body_median_size: float,
    *,
    is_italic: bool = False,
) -> bool:
    """Heuristically identify section or subsection headings."""
    stripped = normalize_ligatures(text).strip()
    if not stripped or len(stripped) >= 200 or ("\n" in stripped and len(stripped) > 120):
        return False

    collapsed = _collapse_letter_spaced(stripped)
    if _MATH_OP_RE.search(stripped) or re.search(r"[\ue000-\uf8ff]", stripped):
        return False
    if _ACADEMIC_HEADING_RE.match(collapsed) and len(collapsed) < 120:
        return True
    if len(re.findall(r"[A-Za-z\u4e00-\u9fff]", stripped)) < 3:
        return False
    if len(stripped) <= 24 and stripped.endswith("."):
        return False

    if _IEEE_ROMAN_HEADING_RE.match(stripped):
        return True
    if (is_bold or is_italic) and _IEEE_LETTER_SUBHEADING_RE.match(stripped):
        return True
    if _NUMBERED_SUBHEADING_RE.match(stripped) and (is_bold or is_italic or len(stripped) < 90):
        return True
    return bool(
        body_median_size > 0 and font_size >= 1.15 * body_median_size and len(stripped) < 180
    )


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
    translate_captions: bool = True,
    is_italic: bool = False,
) -> tuple[str, bool, str | None]:
    """Classify a PDF block into (block_type, translatable, skip_reason)."""
    stripped = normalize_ligatures(text).strip()
    if not stripped:
        return ("empty", False, "empty_block")

    if _IEEE_BOILERPLATE_RE.match(stripped) and len(stripped) < 260:
        return ("header_footer", False, "header_footer")

    # Page header/footer margins (top 6% or bottom 8% with short running text/page numbers).
    if (
        page_height > 0
        and (y1 <= page_height * 0.06 or y0 >= page_height * 0.92)
        and len(stripped) < 160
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
        if translate_captions:
            return ("caption", True, None)
        return ("caption", False, "captions_excluded")

    if is_heading_block(
        stripped,
        font_size,
        is_bold,
        body_median_size,
        is_italic=is_italic,
    ):
        return ("heading", True, None)

    return ("paragraph", True, None)
