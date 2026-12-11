"""Adaptive PDF typesetting, font subsetting, and mono/bilingual rendering."""

from __future__ import annotations

import contextlib
import html
import re
from pathlib import Path

import pymupdf

from agy_translate.models import OutputMode, RenderStats
from agy_translate.pdf_engine.ir import DocumentIR, IRBlock
from agy_translate.translatability.masking import unmask_text

_CJK_LATIN_BEFORE_RE = re.compile(r"([\u4e00-\u9fff])([A-Za-z0-9])")
_CJK_LATIN_AFTER_RE = re.compile(r"([A-Za-z0-9])([\u4e00-\u9fff])")
_URL_PROTECT_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)


def apply_cjk_latin_spacing(text: str) -> str:
    """Insert spacing between CJK ideographs and adjacent Latin/digits without mutating URLs."""
    protected_urls: list[str] = []

    def _stash_url(match: re.Match[str]) -> str:
        idx = len(protected_urls)
        protected_urls.append(match.group(0))
        return f"\x00URL{idx}\x00"

    stashed = _URL_PROTECT_RE.sub(_stash_url, text)
    spaced = _CJK_LATIN_BEFORE_RE.sub(r"\1 \2", stashed)
    spaced = _CJK_LATIN_AFTER_RE.sub(r"\1 \2", spaced)

    for idx, url in enumerate(protected_urls):
        spaced = spaced.replace(f"\x00URL{idx}\x00", url)
    return spaced


def _is_cjk_target(target_lang: str) -> bool:
    lowered = target_lang.lower()
    return lowered.startswith(("zh", "ja", "ko"))


def split_translated_text_across_blocks(
    translated_text: str,
    blocks: list[IRBlock],
) -> list[str]:
    """Proportionally split a stitched translation across its original physical blocks."""
    if len(blocks) <= 1:
        return [translated_text]

    weights = [max(1, len(b.raw_text.strip())) for b in blocks]
    total_weight = sum(weights)
    total_len = len(translated_text)
    if total_len == 0:
        return ["" for _ in blocks]

    slices: list[str] = []
    cursor = 0
    for idx, weight in enumerate(weights):
        if idx == len(weights) - 1:
            slices.append(translated_text[cursor:].strip())
            break
        target_end = cursor + round(total_len * (weight / total_weight))
        target_end = max(cursor + 1, min(total_len, target_end))
        # Snap to nearest boundary within a small window to avoid splitting Latin words.
        best_pos = target_end
        window_start = max(cursor + 1, target_end - 25)
        window_end = min(total_len, target_end + 25)
        for ch_set in ("。！？.!?", " ", "，,"):
            found = False
            for offset in range(0, 26):
                for candidate in (target_end + offset, target_end - offset):
                    if (
                        window_start <= candidate < window_end
                        and translated_text[candidate] in ch_set
                    ):
                        best_pos = candidate + (0 if ch_set == " " else 1)
                        found = True
                        break
                if found:
                    break
            if found:
                break
        slices.append(translated_text[cursor:best_pos].strip())
        cursor = best_pos
    return slices


def _color_int_to_hex(color: int) -> str:
    r = (color >> 16) & 0xFF
    g = (color >> 8) & 0xFF
    b = color & 0xFF
    return f"#{r:02x}{g:02x}{b:02x}"


def _build_block_css(block: IRBlock, font_size: float, line_height: float) -> str:
    family = "serif" if block.is_serif else "sans-serif"
    weight = "bold" if block.is_bold else "normal"
    color_hex = _color_int_to_hex(block.color)
    return (
        f"p {{ margin: 0; padding: 0; font-family: {family}; "
        f"font-size: {font_size:.2f}pt; font-weight: {weight}; "
        f"line-height: {line_height:.2f}; color: {color_hex}; }}"
    )


def _measure_story_fits(html_text: str, css: str, rect: pymupdf.Rect) -> bool:
    story = pymupdf.Story(html=html_text, user_css=css)
    more, _ = story.place(rect)
    return bool(more == 0)


def _fit_adaptive_css(
    html_text: str,
    block: IRBlock,
    rect: pymupdf.Rect,
) -> tuple[str, bool]:
    """Iteratively shrink font scale from 1.00 down to 0.70 until block fits rect."""
    base_size = max(7.0, block.font_size)
    scales = [1.00, 0.95, 0.90, 0.85, 0.80, 0.75, 0.70]

    for scale in scales:
        font_size = max(6.0, base_size * scale)
        line_height = 1.25 if scale >= 0.95 else (1.18 if scale >= 0.85 else 1.10)
        css = _build_block_css(block, font_size, line_height)
        if _measure_story_fits(html_text, css, rect):
            return css, scale < 1.0

    # Fallback floor at 0.70 scale.
    floor_css = _build_block_css(block, max(6.0, base_size * 0.70), 1.08)
    return floor_css, True


def render_pdf_outputs(
    *,
    ir: DocumentIR,
    chunk_translations: dict[str, tuple[str, str | None]],
    target_lang: str,
    output_mode: OutputMode,
    output_dir: Path,
) -> tuple[dict[str, str], RenderStats]:
    """Reconstruct mono and/or bilingual PDFs from IR and saved chunk translations."""
    source_path = Path(ir.source_pdf_path)
    if not source_path.is_file():
        raise FileNotFoundError(f"Source PDF missing: {source_path}")

    output_dir.mkdir(parents=True, exist_ok=True)
    block_map: dict[str, IRBlock] = {b.block_id: b for b in ir.blocks}
    block_render_text: dict[str, tuple[IRBlock, str]] = {}
    cjk_target = _is_cjk_target(target_lang)

    for chunk in ir.chunks:
        entry = chunk_translations.get(chunk.chunk_id)
        if entry is None:
            continue
        action, translated = entry
        if action != "translate" or not translated or not translated.strip():
            continue

        unmasked = unmask_text(translated.strip(), chunk.placeholders)
        if cjk_target:
            unmasked = apply_cjk_latin_spacing(unmasked)

        target_blocks = [block_map[bid] for bid in chunk.block_ids if bid in block_map]
        if not target_blocks:
            continue

        slices = split_translated_text_across_blocks(unmasked, target_blocks)
        for blk, text_slice in zip(target_blocks, slices, strict=True):
            if text_slice:
                block_render_text[blk.block_id] = (blk, text_slice)

    blocks_by_page: dict[int, list[tuple[IRBlock, str]]] = {}
    for blk, text_slice in block_render_text.values():
        blocks_by_page.setdefault(blk.page_index, []).append((blk, text_slice))

    overflow_scaled_paragraphs = 0
    stem = source_path.stem
    mono_path = output_dir / f"{stem}.{target_lang}.mono.pdf"
    bilingual_path = output_dir / f"{stem}.{target_lang}.bilingual.pdf"

    with pymupdf.open(source_path) as trans_doc:
        for page_idx, page_items in blocks_by_page.items():
            page = trans_doc[page_idx]
            if ir.is_scanned:
                for blk, _ in page_items:
                    rect = pymupdf.Rect(blk.bbox.x0, blk.bbox.y0, blk.bbox.x1, blk.bbox.y1)
                    page.draw_rect(rect, color=None, fill=(1, 1, 1), overlay=True)
            else:
                for blk, _ in page_items:
                    rect = pymupdf.Rect(blk.bbox.x0, blk.bbox.y0, blk.bbox.x1, blk.bbox.y1)
                    page.add_redact_annot(rect, fill=None)
                page.apply_redactions(
                    images=int(getattr(pymupdf, "PDF_REDACT_IMAGE_NONE", 0)),
                    graphics=int(getattr(pymupdf, "PDF_REDACT_LINE_ART_NONE", 0)),
                )

            for blk, text_slice in page_items:
                rect = pymupdf.Rect(blk.bbox.x0, blk.bbox.y0, blk.bbox.x1, blk.bbox.y1)
                escaped = html.escape(text_slice)
                html_text = f"<p>{escaped}</p>"
                css, was_scaled = _fit_adaptive_css(html_text, blk, rect)
                if was_scaled:
                    overflow_scaled_paragraphs += 1
                page.insert_htmlbox(rect, html_text, css=css, overlay=True)

        with contextlib.suppress(Exception):
            trans_doc.subset_fonts()

        mono_bytes = trans_doc.tobytes(garbage=3, deflate=True)
        if output_mode in ("mono", "both"):
            mono_path.write_bytes(mono_bytes)

        outputs: dict[str, str] = {}
        if output_mode in ("mono", "both"):
            outputs["mono_pdf"] = str(mono_path.resolve())

        if output_mode in ("bilingual", "both"):
            with (
                pymupdf.open(source_path) as orig_doc,
                pymupdf.open(stream=mono_bytes, filetype="pdf") as rendered_doc,
                pymupdf.open() as bi_doc,
            ):
                for idx in range(orig_doc.page_count):
                    orig_page = orig_doc[idx]
                    trans_page = rendered_doc[idx]
                    ow, oh = float(orig_page.rect.width), float(orig_page.rect.height)
                    tw, th = float(trans_page.rect.width), float(trans_page.rect.height)
                    out_page = bi_doc.new_page(width=ow + tw, height=max(oh, th))
                    out_page.show_pdf_page(pymupdf.Rect(0, 0, ow, oh), orig_doc, idx)
                    out_page.show_pdf_page(pymupdf.Rect(ow, 0, ow + tw, th), rendered_doc, idx)
                    out_page.draw_line(
                        pymupdf.Point(ow, 0),
                        pymupdf.Point(ow, max(oh, th)),
                        color=(0.82, 0.82, 0.82),
                        width=0.75,
                    )
                bi_doc.save(bilingual_path, garbage=3, deflate=True)
            outputs["bilingual_pdf"] = str(bilingual_path.resolve())

    translated_sections = sum(1 for s in ir.sections if s.status != "SKIPPED")
    skipped_sections = sum(1 for s in ir.sections if s.status == "SKIPPED")
    stats = RenderStats(
        total_sections=len(ir.sections),
        translated_sections=translated_sections,
        skipped_sections=skipped_sections,
        overflow_scaled_paragraphs=overflow_scaled_paragraphs,
        engine_used=ir.engine_used,
    )
    return outputs, stats
