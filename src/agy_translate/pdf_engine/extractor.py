"""PDF pre-flight inspection, layout IR extraction, reading order, and paragraph stitching."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any

import pymupdf

from agy_translate.models import SectionStatus
from agy_translate.pdf_engine.babeldoc_adapter import HybridEngineSelector
from agy_translate.pdf_engine.ir import (
    BBox,
    DocumentIR,
    IRBlock,
    IRChunk,
    IRSection,
    SpanInfo,
)
from agy_translate.pdf_engine.ocr import DefaultOCRProvider, OCRProvider
from agy_translate.translatability.classifier import (
    classify_block,
    is_reference_heading,
)
from agy_translate.translatability.language import (
    analyze_language_distribution,
    langs_match,
)
from agy_translate.translatability.masking import (
    PlaceholderRecord,
    is_math_font,
    is_math_text,
    mask_inline_patterns,
    mask_spans,
)

_SENTENCE_END_RE = re.compile(r"[.!?:。！？]\s*$")
_LOWERCASE_START_RE = re.compile(r"^[a-z]")


@dataclass(frozen=True)
class InspectionData:
    """Pre-flight PDF inspection summary."""

    source_sha256: str
    page_count: int
    is_scanned: bool
    recommended_engine: str
    detected_primary_lang: str | None
    target_lang_ratio: float
    needs_translation: bool
    skip_reason: str | None
    warnings: list[str]


def _compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def inspect_pdf_file(
    pdf_path: Path,
    target_lang: str,
    *,
    force_translate: bool = False,
    target_lang_threshold: float = 0.85,
    scanned_ratio_threshold: float = 0.10,
) -> InspectionData:
    """Perform fast pre-flight PDF inspection for scanned status and Tier-1 language check."""
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")

    sha256 = _compute_file_sha256(pdf_path)
    warnings: list[str] = []
    sampled_segments: list[str] = []
    pages_with_text = 0

    with pymupdf.open(pdf_path) as doc:
        page_count = doc.page_count
        for page in doc:
            raw_text = page.get_text("text") or ""
            if len(raw_text.strip()) >= 20:
                pages_with_text += 1

            page_height = float(page.rect.height)
            blocks = page.get_text("blocks") or []
            for blk in blocks:
                if len(blk) < 7 or int(blk[6]) != 0:
                    continue
                _, y0, _, y1, text, _, _ = blk[:7]
                cleaned = str(text).strip()
                if not cleaned or len(cleaned) < 15:
                    continue
                if page_height > 0 and (
                    float(y1) <= page_height * 0.055 or float(y0) >= page_height * 0.945
                ):
                    continue
                sampled_segments.append(cleaned)

    text_ratio = (pages_with_text / page_count) if page_count > 0 else 0.0
    is_scanned = page_count > 0 and text_ratio < scanned_ratio_threshold
    recommended_engine = HybridEngineSelector.recommended_engine(is_scanned)

    if is_scanned:
        warnings.append(
            "Scanned or image-only PDF detected; OCR fallback mode will be used, "
            "which may slightly reduce layout fidelity compared to native digital PDFs."
        )

    lang_analysis = analyze_language_distribution(sampled_segments, target_lang)
    detected_primary_lang = lang_analysis.primary_lang
    target_lang_ratio = lang_analysis.target_lang_ratio

    needs_translation = True
    skip_reason: str | None = None
    if not is_scanned and target_lang_ratio >= target_lang_threshold and not force_translate:
        needs_translation = False
        skip_reason = f"Document is already predominantly in target language ({target_lang})."

    return InspectionData(
        source_sha256=sha256,
        page_count=page_count,
        is_scanned=is_scanned,
        recommended_engine=recommended_engine,
        detected_primary_lang=detected_primary_lang,
        target_lang_ratio=target_lang_ratio,
        needs_translation=needs_translation,
        skip_reason=skip_reason,
        warnings=warnings,
    )


def _rect_intersects_any(bbox: BBox, rects: list[pymupdf.Rect]) -> bool:
    if not rects:
        return False
    block_rect = pymupdf.Rect(bbox.x0, bbox.y0, bbox.x1, bbox.y1)
    area = max(1.0, block_rect.get_area())
    for table_rect in rects:
        inter = block_rect & table_rect
        if not inter.is_empty and float(inter.get_area() / area) >= 0.35:
            return True
    return False


def _join_lines_dehyphenated(line_texts: list[str]) -> str:
    if not line_texts:
        return ""
    merged = line_texts[0].strip()
    for nxt in line_texts[1:]:
        nxt_stripped = nxt.strip()
        if not nxt_stripped:
            continue
        if merged.endswith("-") and not merged.endswith("--") and nxt_stripped[0].islower():
            merged = merged[:-1] + nxt_stripped
        else:
            merged = f"{merged} {nxt_stripped}"
    return merged


def _sort_blocks_reading_order(
    raw_blocks: list[dict[str, Any]],
    page_width: float,
) -> list[tuple[dict[str, Any], int]]:
    """Sort blocks into multi-column reading order and assign column indices."""
    if not raw_blocks or page_width <= 0:
        return [(b, 0) for b in raw_blocks]

    mid_x = page_width / 2.0
    full_width_threshold = page_width * 0.56

    def _is_full_width(blk: dict[str, Any]) -> bool:
        x0, _, x1, _ = blk["bbox"]
        spans_center = x0 < mid_x - 20 and x1 > mid_x + 20
        return bool((x1 - x0) >= full_width_threshold and spans_center)

    sorted_by_y = sorted(raw_blocks, key=lambda b: (b["bbox"][1], b["bbox"][0]))

    # Partition into vertical zones separated by full-width blocks (title, abstract, spanning fig).
    ordered: list[tuple[dict[str, Any], int]] = []
    zone_buffer: list[dict[str, Any]] = []

    def _flush_zone() -> None:
        if not zone_buffer:
            return
        left_col: list[dict[str, Any]] = []
        right_col: list[dict[str, Any]] = []
        for item in zone_buffer:
            x0, _, x1, _ = item["bbox"]
            center_x = (x0 + x1) / 2.0
            if center_x <= mid_x:
                left_col.append(item)
            else:
                right_col.append(item)
        left_col.sort(key=lambda b: (b["bbox"][1], b["bbox"][0]))
        right_col.sort(key=lambda b: (b["bbox"][1], b["bbox"][0]))
        for item in left_col:
            ordered.append((item, 0))
        for item in right_col:
            ordered.append((item, 1 if left_col else 0))
        zone_buffer.clear()

    for blk in sorted_by_y:
        if _is_full_width(blk):
            _flush_zone()
            ordered.append((blk, 0))
        else:
            zone_buffer.append(blk)
    _flush_zone()
    return ordered


def _reindex_placeholders(
    text: str,
    placeholders: list[PlaceholderRecord],
    start_idx: int,
) -> tuple[str, list[PlaceholderRecord], int]:
    """Re-number {vN} tokens monotonically starting at start_idx."""
    if not placeholders:
        return text, [], start_idx

    mapping: dict[str, str] = {}
    reindexed: list[PlaceholderRecord] = []
    next_idx = start_idx
    for ph in placeholders:
        new_tok = f"{{v{next_idx}}}"
        next_idx += 1
        mapping[ph.token] = new_tok
        reindexed.append(ph.model_copy(update={"token": new_tok}))

    def _sub(match: re.Match[str]) -> str:
        tok = match.group(0)
        return mapping.get(tok, tok)

    new_text = re.sub(r"\{v\d+\}", _sub, text)
    return new_text, reindexed, next_idx


def _should_stitch_paragraphs(prev_blk: IRBlock, curr_blk: IRBlock) -> bool:
    if prev_blk.block_type != "paragraph" or curr_blk.block_type != "paragraph":
        return False
    if not prev_blk.translatable or not curr_blk.translatable:
        return False
    prev_text = prev_blk.raw_text.strip()
    curr_text = curr_blk.raw_text.strip()
    if not prev_text or not curr_text:
        return False
    if _SENTENCE_END_RE.search(prev_text):
        return False
    # Cross-column or cross-page continuation typically starts lowercase or continues a hyphen.
    same_page_cross_col = (
        prev_blk.page_index == curr_blk.page_index and prev_blk.column != curr_blk.column
    )
    cross_page = curr_blk.page_index == prev_blk.page_index + 1
    if not (same_page_cross_col or cross_page):
        return False
    return bool(prev_text.endswith("-") or _LOWERCASE_START_RE.match(curr_text))


def _stitch_block_texts(
    prev_text: str,
    prev_ph: list[PlaceholderRecord],
    curr_text: str,
    curr_ph: list[PlaceholderRecord],
) -> tuple[str, list[PlaceholderRecord]]:
    start_idx = len(prev_ph)
    adj_curr_text, adj_curr_ph, _ = _reindex_placeholders(curr_text, curr_ph, start_idx)
    if prev_text.endswith("-") and not prev_text.endswith("--") and adj_curr_text[:1].islower():
        joined = prev_text[:-1] + adj_curr_text
    else:
        joined = f"{prev_text} {adj_curr_text}"
    return joined, [*prev_ph, *adj_curr_ph]


def extract_document_ir(
    *,
    job_id: str,
    pdf_path: Path,
    target_lang: str,
    is_scanned: bool,
    force_translate: bool = False,
    translate_references: bool = False,
    translate_tables: bool = True,
    section_max_chars: int = 2600,
    ocr_provider: OCRProvider | None = None,
) -> DocumentIR:
    """Extract layout-aware DocumentIR, mask placeholders, stitch paragraphs, and build sections."""
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")

    engine_used = HybridEngineSelector.active_engine_name(is_scanned)
    blocks: list[IRBlock] = []

    with pymupdf.open(pdf_path) as doc:
        page_count = doc.page_count
        pdf_meta_title = str((doc.metadata or {}).get("title") or "").strip()

        if is_scanned:
            provider = ocr_provider or DefaultOCRProvider()
            blk_counter = 0
            for page_idx, page in enumerate(doc):
                ocr_blocks = provider.extract_page_blocks(page, page_idx)
                for ob in ocr_blocks:
                    masked = mask_inline_patterns(ob.text)
                    est_font = max(8.0, min(18.0, ob.bbox.height * 0.65))
                    blocks.append(
                        IRBlock(
                            block_id=f"blk_{blk_counter:05d}",
                            page_index=page_idx,
                            bbox=ob.bbox,
                            block_type="paragraph",
                            raw_text=ob.text,
                            masked_text=masked.masked_text,
                            placeholders=masked.placeholders,
                            font_size=round(est_font, 2),
                            is_bold=False,
                            is_serif=False,
                            color=0,
                            translatable=True,
                            skip_reason=None,
                            column=0,
                        )
                    )
                    blk_counter += 1
        else:
            raw_page_entries: list[tuple[int, float, dict[str, Any], int, bool]] = []
            all_body_sizes: list[float] = []

            for page_idx, page in enumerate(doc):
                page_width = float(page.rect.width)
                page_height = float(page.rect.height)
                table_rects: list[pymupdf.Rect] = []
                try:
                    finder = page.find_tables()
                    for tbl in finder.tables:
                        table_rects.append(pymupdf.Rect(tbl.bbox))
                except Exception:
                    table_rects = []

                text_dict = page.get_text("dict")
                raw_text_blocks = [
                    b for b in text_dict.get("blocks", []) if int(b.get("type", 0)) == 0
                ]
                ordered_blocks = _sort_blocks_reading_order(raw_text_blocks, page_width)

                for blk, col_idx in ordered_blocks:
                    x0, y0, x1, y1 = blk["bbox"]
                    bbox = BBox(x0=float(x0), y0=float(y0), x1=float(x1), y1=float(y1))
                    in_table = _rect_intersects_any(bbox, table_rects)
                    for line in blk.get("lines", []):
                        for sp in line.get("spans", []):
                            txt = str(sp.get("text", "")).strip()
                            if len(txt) >= 3:
                                all_body_sizes.append(float(sp.get("size", 10.0)))
                    raw_page_entries.append((page_idx, page_height, blk, col_idx, in_table))

            body_median_size = median(all_body_sizes) if all_body_sizes else 10.0
            blk_counter = 0

            for page_idx, page_height, blk, col_idx, in_table in raw_page_entries:
                x0, y0, x1, y1 = blk["bbox"]
                bbox = BBox(x0=float(x0), y0=float(y0), x1=float(x1), y1=float(y1))

                span_models: list[SpanInfo] = []
                line_masked_strings: list[str] = []
                raw_line_strings: list[str] = []
                block_placeholders: list[PlaceholderRecord] = []
                span_sizes: list[float] = []
                bold_chars = 0
                serif_chars = 0
                total_chars = 0
                font_char_counts: dict[str, int] = {}
                dominant_color = 0

                for line in blk.get("lines", []):
                    line_spans: list[SpanInfo] = []
                    raw_line_parts: list[str] = []
                    for sp in line.get("spans", []):
                        txt = str(sp.get("text", ""))
                        if not txt:
                            continue
                        fsize = float(sp.get("size", body_median_size))
                        fname = str(sp.get("font", ""))
                        flags = int(sp.get("flags", 0))
                        color = int(sp.get("color", 0))
                        sx0, sy0, sx1, sy1 = sp.get("bbox", blk["bbox"])
                        sinfo = SpanInfo(
                            text=txt,
                            font_name=fname,
                            font_size=fsize,
                            flags=flags,
                            color=color,
                            bbox=BBox(x0=float(sx0), y0=float(sy0), x1=float(sx1), y1=float(sy1)),
                        )
                        line_spans.append(sinfo)
                        span_models.append(sinfo)
                        raw_line_parts.append(txt)

                        char_len = len(txt.strip())
                        if char_len > 0:
                            span_sizes.append(fsize)
                            total_chars += char_len
                            if (flags & 16) or "bold" in fname.lower():
                                bold_chars += char_len
                            if (flags & 4) or "serif" in fname.lower() or "times" in fname.lower():
                                serif_chars += char_len
                            font_char_counts[fname] = font_char_counts.get(fname, 0) + char_len
                            dominant_color = color

                    if not line_spans:
                        continue
                    line_med = median([s.font_size for s in line_spans])
                    masked_line, line_phs = mask_spans(
                        line_spans,
                        line_median_size=line_med,
                        start_index=len(block_placeholders),
                    )
                    block_placeholders.extend(line_phs)
                    line_masked_strings.append(masked_line)
                    raw_line_strings.append("".join(raw_line_parts))

                raw_text = _join_lines_dehyphenated(raw_line_strings).strip()
                if not raw_text:
                    continue
                prelim_masked = _join_lines_dehyphenated(line_masked_strings).strip()
                inline_res = mask_inline_patterns(prelim_masked, block_placeholders)

                dominant_font = (
                    max(font_char_counts.items(), key=lambda item: item[1])[0]
                    if font_char_counts
                    else ""
                )
                avg_font_size = round(median(span_sizes), 2) if span_sizes else body_median_size
                is_bold = total_chars > 0 and (bold_chars / total_chars) >= 0.5
                is_serif = total_chars > 0 and (serif_chars / total_chars) >= 0.5

                non_ws_spans = [s for s in span_models if s.text.strip()]
                all_math_spans = bool(non_ws_spans) and all(
                    is_math_font(s.font_name) or is_math_text(s.text) for s in non_ws_spans
                )

                block_type, translatable, skip_reason = classify_block(
                    text=raw_text,
                    y0=bbox.y0,
                    y1=bbox.y1,
                    page_height=page_height,
                    font_size=avg_font_size,
                    is_bold=is_bold,
                    dominant_font=dominant_font,
                    body_median_size=body_median_size,
                    in_table=in_table,
                    translate_tables=translate_tables,
                    all_math_spans=all_math_spans,
                )

                blocks.append(
                    IRBlock(
                        block_id=f"blk_{blk_counter:05d}",
                        page_index=page_idx,
                        bbox=bbox,
                        block_type=block_type,
                        raw_text=raw_text,
                        masked_text=inline_res.masked_text,
                        placeholders=inline_res.placeholders,
                        font_size=avg_font_size,
                        is_bold=is_bold,
                        is_serif=is_serif,
                        color=dominant_color,
                        translatable=translatable,
                        skip_reason=skip_reason,
                        column=col_idx,
                    )
                )
                blk_counter += 1

    # Extract title and abstract sample.
    page0_blocks = [b for b in blocks if b.page_index == 0 and b.block_type != "header_footer"]
    if page0_blocks:
        title_block = max(page0_blocks[:5], key=lambda b: b.font_size)
        title = title_block.raw_text.strip()
    elif pdf_meta_title:
        title = pdf_meta_title
    else:
        title = pdf_path.stem

    abstract_sample = ""
    for idx, ir_blk in enumerate(blocks):
        if re.match(r"^(?:\d+\.?\s*)?(abstract|摘要)\b", ir_blk.raw_text.strip(), re.IGNORECASE):
            if len(ir_blk.raw_text.strip()) > 40:
                abstract_sample = ir_blk.raw_text.strip()[:500]
                break
            if idx + 1 < len(blocks):
                abstract_sample = blocks[idx + 1].raw_text.strip()[:500]
                break
    if not abstract_sample:
        para_texts = [b.raw_text.strip() for b in blocks if b.block_type == "paragraph"]
        abstract_sample = para_texts[0][:500] if para_texts else title[:500]

    # Build stitched chunks and logical sections.
    translatable_blocks = [b for b in blocks if b.translatable]
    stitched_units: list[tuple[str, list[IRBlock], str, list[PlaceholderRecord]]] = []

    idx = 0
    while idx < len(translatable_blocks):
        curr = translatable_blocks[idx]
        group_blocks = [curr]
        combined_text = curr.masked_text
        combined_ph = list(curr.placeholders)

        while idx + 1 < len(translatable_blocks) and _should_stitch_paragraphs(
            group_blocks[-1], translatable_blocks[idx + 1]
        ):
            nxt = translatable_blocks[idx + 1]
            combined_text, combined_ph = _stitch_block_texts(
                combined_text,
                combined_ph,
                nxt.masked_text,
                nxt.placeholders,
            )
            group_blocks.append(nxt)
            idx += 1

        stitched_units.append((curr.block_type, group_blocks, combined_text, combined_ph))
        idx += 1

    # Group into logical sections by heading and split oversized sections.
    raw_sections: list[
        tuple[str, bool, list[tuple[str, list[IRBlock], str, list[PlaceholderRecord]]]]
    ] = []
    current_title = "Front Matter & Abstract"
    current_is_ref = False
    current_units: list[tuple[str, list[IRBlock], str, list[PlaceholderRecord]]] = []

    for unit in stitched_units:
        btype, gblocks, _, _ = unit
        unit_text = gblocks[0].raw_text.strip()
        if btype == "heading":
            if current_units:
                raw_sections.append((current_title, current_is_ref, current_units))
                current_units = []
            current_title = unit_text
            current_is_ref = is_reference_heading(unit_text)
            current_units.append(unit)
        else:
            current_units.append(unit)

    if current_units:
        raw_sections.append((current_title, current_is_ref, current_units))

    # Split oversized non-skipped sections at section_max_chars boundary.
    balanced_sections: list[
        tuple[str, bool, list[tuple[str, list[IRBlock], str, list[PlaceholderRecord]]]]
    ] = []
    for sec_title, is_ref, units in raw_sections:
        if is_ref and not translate_references:
            balanced_sections.append((sec_title, True, units))
            continue

        total_chars = sum(len(u[2]) for u in units)
        if total_chars <= section_max_chars or len(units) <= 1:
            balanced_sections.append((sec_title, is_ref, units))
            continue

        part_idx = 1
        bucket: list[tuple[str, list[IRBlock], str, list[PlaceholderRecord]]] = []
        bucket_chars = 0
        for unit in units:
            ulen = len(unit[2])
            if bucket and bucket_chars + ulen > section_max_chars:
                suffix = "" if part_idx == 1 else f" (Part {part_idx})"
                balanced_sections.append((f"{sec_title}{suffix}", is_ref, bucket))
                part_idx += 1
                bucket = [unit]
                bucket_chars = ulen
            else:
                bucket.append(unit)
                bucket_chars += ulen
        if bucket:
            suffix = "" if part_idx == 1 else f" (Part {part_idx})"
            balanced_sections.append((f"{sec_title}{suffix}", is_ref, bucket))

    sections: list[IRSection] = []
    chunks: list[IRChunk] = []
    chunk_counter = 0

    for sec_idx, (sec_title, is_ref, units) in enumerate(balanced_sections):
        sec_id = f"sec_{sec_idx:02d}"
        sample_texts = [u[0] for u in [(b[0].raw_text, b) for _, b, _, _ in units]]
        lang_info = analyze_language_distribution(sample_texts, target_lang)

        sec_status: SectionStatus = "PENDING"
        sec_skip_reason: str | None = None
        sec_chunk_ids: list[str] = []
        est_chars = 0

        if is_ref and not translate_references:
            sec_status = "SKIPPED"
            sec_skip_reason = "references_excluded"
        elif (
            not is_scanned
            and lang_info.total_detectable_chars >= 40
            and lang_info.target_lang_ratio >= 0.85
            and langs_match(lang_info.primary_lang, target_lang)
            and not force_translate
        ):
            sec_status = "SKIPPED"
            sec_skip_reason = "SKIP_ALREADY_TARGET"
        else:
            for btype, gblocks, masked_txt, phs in units:
                cid = f"chk_{chunk_counter:04d}"
                chunk_counter += 1
                sec_chunk_ids.append(cid)
                est_chars += len(masked_txt)
                chunks.append(
                    IRChunk(
                        chunk_id=cid,
                        section_id=sec_id,
                        block_type=btype,
                        block_ids=[b.block_id for b in gblocks],
                        source_masked_text=masked_txt,
                        placeholders=phs,
                    )
                )

        sections.append(
            IRSection(
                section_id=sec_id,
                title=sec_title,
                detected_lang=lang_info.primary_lang,
                status=sec_status,
                skip_reason=sec_skip_reason,
                chunk_ids=sec_chunk_ids,
                estimated_chars=est_chars,
            )
        )

    return DocumentIR(
        job_id=job_id,
        source_pdf_path=str(pdf_path.resolve()),
        page_count=page_count,
        is_scanned=is_scanned,
        engine_used=engine_used,
        title=title,
        abstract_sample=abstract_sample,
        blocks=blocks,
        sections=sections,
        chunks=chunks,
    )
