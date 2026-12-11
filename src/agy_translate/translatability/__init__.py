"""Two-tier translatability gate: language detection, masking, and classification."""

from agy_translate.translatability.classifier import (
    classify_block,
    is_caption_text,
    is_heading_block,
    is_monospace_font,
    is_reference_heading,
    normalize_ligatures,
)
from agy_translate.translatability.language import (
    LanguageAnalysis,
    analyze_language_distribution,
    detect_chinese_script,
    detect_segment_language,
    langs_match,
    normalize_lang_code,
)
from agy_translate.translatability.masking import (
    MaskResult,
    PlaceholderRecord,
    is_math_font,
    is_math_text,
    mask_inline_patterns,
    mask_spans,
    unmask_text,
    validate_placeholders,
)

__all__ = [
    "LanguageAnalysis",
    "MaskResult",
    "PlaceholderRecord",
    "analyze_language_distribution",
    "classify_block",
    "detect_chinese_script",
    "detect_segment_language",
    "is_caption_text",
    "is_heading_block",
    "is_math_font",
    "is_math_text",
    "is_monospace_font",
    "is_reference_heading",
    "langs_match",
    "mask_inline_patterns",
    "mask_spans",
    "normalize_lang_code",
    "normalize_ligatures",
    "unmask_text",
    "validate_placeholders",
]
