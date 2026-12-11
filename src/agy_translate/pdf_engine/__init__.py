"""Hybrid PDF engine: inspection, IR extraction, OCR fallback, and adaptive rendering."""

from agy_translate.pdf_engine.babeldoc_adapter import HybridEngineSelector, is_babeldoc_available
from agy_translate.pdf_engine.extractor import (
    InspectionData,
    extract_document_ir,
    inspect_pdf_file,
)
from agy_translate.pdf_engine.ir import (
    BBox,
    DocumentIR,
    IRBlock,
    IRChunk,
    IRSection,
    SpanInfo,
    load_ir,
    save_ir,
)
from agy_translate.pdf_engine.ocr import DefaultOCRProvider, OCRBlock, OCRProvider
from agy_translate.pdf_engine.renderer import (
    apply_cjk_latin_spacing,
    render_pdf_outputs,
    split_translated_text_across_blocks,
)

__all__ = [
    "BBox",
    "DefaultOCRProvider",
    "DocumentIR",
    "HybridEngineSelector",
    "IRBlock",
    "IRChunk",
    "IRSection",
    "InspectionData",
    "OCRBlock",
    "OCRProvider",
    "SpanInfo",
    "apply_cjk_latin_spacing",
    "extract_document_ir",
    "inspect_pdf_file",
    "is_babeldoc_available",
    "load_ir",
    "render_pdf_outputs",
    "save_ir",
    "split_translated_text_across_blocks",
]
