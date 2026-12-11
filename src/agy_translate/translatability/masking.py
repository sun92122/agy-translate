"""Tier 2 element masking, unmasking, and strict {vN} placeholder verification."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from typing import Protocol

from pydantic import BaseModel

from agy_translate.models import PlaceholderMismatchDetail

_MATH_FONT_RE = re.compile(
    r"(CMMI|CMSY|CMEX|MSAM|MSBM|MTMI|MTSY|Symbol|CambriaMath|STIX|LatinModernMath|"
    r"TeXGyre.*Math|EUFM|EUSM|MathJax|Asana-Math|XITS-Math|DejaVuMath)",
    re.IGNORECASE,
)

_MATH_CHARS_RE = re.compile(r"[∑∫∏∮≤≥≠≈≡∈∉⊂⊃⊆⊇∪∩∀∃→←↔⇒⇔×÷±∓∞∂∇√∝∧∨¬⊕⊗ℝℤℕℚℂ𝔼α-ωΑ-Ω]")

_EXISTING_PH_RE = re.compile(r"\{v(\d+)\}")
_MALFORMED_PH_RE = re.compile(r"(\{\s+v\d+\s*\}|\{\s*v\d+\s+\}|\{V\d+\}|｛[vV]\d+｝)")

# Patterns masked in text after span-level math detection.
_INLINE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("latex", re.compile(r"(?<!\\)\$[^$\n]{1,200}(?<!\\)\$|\\\([^\n]{1,200}?\\\)")),
    ("code", re.compile(r"`[^`\n]{1,120}`")),
    ("url", re.compile(r"https?://[^\s)\]>]+|www\.[^\s)\]>]+|\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
    ("url", re.compile(r"\b10\.\d{4,9}/[^\s,;)\]]+")),
    ("citation", re.compile(r"\[\d+(?:\s*[-–,]\s*\d+)*\]")),
    ("math_span", re.compile(r"\bO\([A-Za-z0-9\s^*/+\-·log()]+\)")),
]


class SpanLike(Protocol):
    """Structural protocol for text spans passed into mask_spans."""

    text: str
    font_name: str
    font_size: float


class PlaceholderRecord(BaseModel):
    """Mapping between an opaque {vN} token and its original non-translatable content."""

    token: str
    original_text: str
    kind: str
    font_name: str | None = None
    font_size: float | None = None


class MaskResult(BaseModel):
    """Result of placeholder masking."""

    masked_text: str
    placeholders: list[PlaceholderRecord]


def is_math_font(font_name: str) -> bool:
    """Return True if font name corresponds to a known mathematical/symbol typeface."""
    return bool(_MATH_FONT_RE.search(font_name))


def is_math_text(text: str) -> bool:
    """Return True if text consists predominantly of math operators, symbols, or Greek letters."""
    stripped = text.strip()
    if not stripped:
        return False
    math_hits = len(_MATH_CHARS_RE.findall(stripped))
    if math_hits == 0:
        return False
    non_space = len(re.sub(r"\s+", "", stripped))
    return non_space > 0 and (math_hits / non_space >= 0.35 or (math_hits >= 2 and non_space <= 12))


def _is_script_math_span(text: str, font_size: float, line_median_size: float) -> bool:
    if line_median_size <= 0:
        return False
    stripped = text.strip()
    if not stripped or len(stripped) > 24:
        return False
    size_ratio = font_size / line_median_size
    if size_ratio < 0.78:
        # Subscript/superscript: treat numeric/symbolic/short variable tokens as math,
        # but keep prose footnote markers intact unless symbolic.
        return bool(re.fullmatch(r"[A-Za-z0-9+\-−=<>ijknmxyzα-ωΑ-Ω,()*]+", stripped))
    return False


def mask_spans(
    spans: Sequence[SpanLike],
    line_median_size: float,
    start_index: int = 0,
) -> tuple[str, list[PlaceholderRecord]]:
    """Mask mathematical spans and scripts into contiguous {vN} placeholders."""
    parts: list[str] = []
    placeholders: list[PlaceholderRecord] = []
    next_idx = start_index

    pending_math_texts: list[str] = []
    pending_font: str | None = None
    pending_size: float | None = None

    def _flush_math() -> None:
        nonlocal next_idx, pending_math_texts, pending_font, pending_size
        if not pending_math_texts:
            return
        combined = "".join(pending_math_texts)
        leading_ws = combined[: len(combined) - len(combined.lstrip())]
        trailing_ws = combined[len(combined.rstrip()) :]
        core = combined.strip()
        if core:
            token = f"{{v{next_idx}}}"
            next_idx += 1
            placeholders.append(
                PlaceholderRecord(
                    token=token,
                    original_text=core,
                    kind="math_span",
                    font_name=pending_font,
                    font_size=pending_size,
                )
            )
            parts.append(f"{leading_ws}{token}{trailing_ws}")
        else:
            parts.append(combined)
        pending_math_texts = []
        pending_font = None
        pending_size = None

    for span in spans:
        text = span.text
        if not text:
            continue
        is_math = (
            is_math_font(span.font_name)
            or is_math_text(text)
            or _is_script_math_span(text, span.font_size, line_median_size)
        )
        if is_math:
            pending_math_texts.append(text)
            pending_font = pending_font or span.font_name
            pending_size = pending_size or span.font_size
        elif pending_math_texts and text.strip() == "":
            # Absorb narrow whitespace inside a contiguous math expression.
            pending_math_texts.append(text)
        else:
            _flush_math()
            parts.append(text)

    _flush_math()
    return "".join(parts), placeholders


def mask_inline_patterns(
    text: str,
    existing_placeholders: list[PlaceholderRecord] | None = None,
) -> MaskResult:
    """Mask inline LaTeX, code, URLs, DOIs, and citations without altering existing {vN} tokens."""
    placeholders = list(existing_placeholders or [])
    used_indices = {int(m.group(1)) for m in _EXISTING_PH_RE.finditer(text)}
    for ph in placeholders:
        match = _EXISTING_PH_RE.fullmatch(ph.token)
        if match:
            used_indices.add(int(match.group(1)))
    next_idx = (max(used_indices) + 1) if used_indices else len(placeholders)

    # Protect existing {vN} tokens during regex scanning.
    protected: list[tuple[int, int]] = [
        (m.start(), m.end()) for m in _EXISTING_PH_RE.finditer(text)
    ]

    def _overlaps(start: int, end: int, intervals: list[tuple[int, int]]) -> bool:
        return any(not (end <= s or start >= e) for s, e in intervals)

    replacements: list[tuple[int, int, str, PlaceholderRecord]] = []
    occupied = list(protected)

    for kind, pattern in _INLINE_PATTERNS:
        for match in pattern.finditer(text):
            start, end = match.span()
            if _overlaps(start, end, occupied):
                continue
            token = f"{{v{next_idx}}}"
            next_idx += 1
            record = PlaceholderRecord(
                token=token,
                original_text=match.group(0),
                kind=kind,
            )
            replacements.append((start, end, token, record))
            occupied.append((start, end))

    if not replacements:
        return MaskResult(masked_text=text, placeholders=placeholders)

    replacements.sort(key=lambda item: item[0])
    out_parts: list[str] = []
    cursor = 0
    for start, end, token, record in replacements:
        out_parts.append(text[cursor:start])
        out_parts.append(token)
        placeholders.append(record)
        cursor = end
    out_parts.append(text[cursor:])

    return MaskResult(masked_text="".join(out_parts), placeholders=placeholders)


def unmask_text(translated_text: str, placeholders: list[PlaceholderRecord]) -> str:
    """Restore {vN} placeholders back to their original non-translatable text."""
    mapping = {ph.token: ph.original_text for ph in placeholders}
    if not mapping:
        return translated_text

    def _replace(match: re.Match[str]) -> str:
        tok = match.group(0)
        return mapping.get(tok, tok)

    return _EXISTING_PH_RE.sub(_replace, translated_text)


def validate_placeholders(
    expected_tokens: list[str],
    translated_text: str,
    chunk_id: str = "",
) -> PlaceholderMismatchDetail | None:
    """Verify exact multiset equality of {vN} placeholders and detect malformed variants."""
    malformed = [m.group(0) for m in _MALFORMED_PH_RE.finditer(translated_text)]
    actual_tokens = [m.group(0) for m in _EXISTING_PH_RE.finditer(translated_text)]

    expected_counts = Counter(expected_tokens)
    actual_counts = Counter(actual_tokens)

    missing: list[str] = []
    for tok, count in expected_counts.items():
        diff = count - actual_counts.get(tok, 0)
        if diff > 0:
            missing.extend([tok] * diff)

    extra: list[str] = []
    for tok, count in actual_counts.items():
        diff = count - expected_counts.get(tok, 0)
        if diff > 0:
            extra.extend([tok] * diff)

    if not missing and not extra and not malformed:
        return None

    reasons: list[str] = []
    if missing:
        reasons.append(f"missing placeholders: {', '.join(missing)}")
    if extra:
        reasons.append(f"unexpected/extra placeholders: {', '.join(extra)}")
    if malformed:
        reasons.append(f"malformed placeholder syntax: {', '.join(malformed)}")

    return PlaceholderMismatchDetail(
        chunk_id=chunk_id,
        reason="; ".join(reasons),
        missing=missing,
        extra=extra,
        malformed=malformed,
    )
