"""Decoupled BabelDOC engine selector without wrapping or subclassing agy as a proxy."""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass


def is_babeldoc_available() -> bool:
    """Return True if the optional BabelDOC package is installed in the environment."""
    return importlib.util.find_spec("babeldoc") is not None


@dataclass(frozen=True)
class HybridEngineSelector:
    """Selects recommended and runtime PDF engine modes for native vs scanned PDFs."""

    @staticmethod
    def recommended_engine(is_scanned: bool) -> str:
        """Return MCP-spec recommended engine identifier."""
        if is_scanned:
            return "babeldoc_ocr_fallback"
        return "babeldoc_native"

    @staticmethod
    def active_engine_name(is_scanned: bool) -> str:
        """Return the active execution engine identifier used during IR extraction/rendering."""
        if is_scanned:
            return "ocr_fallback"
        if is_babeldoc_available():
            return "babeldoc_native"
        return "pymupdf_native"
