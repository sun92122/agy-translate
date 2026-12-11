"""Deterministic service layer implementing the 5 agy-translate MCP tools."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime
from pathlib import Path

from agy_translate.config import AppConfig
from agy_translate.models import (
    ChunkPayload,
    ChunkTranslationItem,
    ExtractIrOutput,
    GetSectionChunksOutput,
    InspectPdfOutput,
    JobStatus,
    OutputMode,
    PlaceholderMismatchDetail,
    RenderTranslatedPdfOutput,
    SaveTranslatedSectionOutput,
)
from agy_translate.pdf_engine.extractor import extract_document_ir, inspect_pdf_file
from agy_translate.pdf_engine.ir import load_ir, save_ir
from agy_translate.pdf_engine.ocr import OCRProvider
from agy_translate.pdf_engine.renderer import render_pdf_outputs
from agy_translate.storage.db import Database
from agy_translate.storage.repository import JobRepository
from agy_translate.translatability.language import normalize_lang_code
from agy_translate.translatability.masking import validate_placeholders


def _generate_job_id() -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    suffix = secrets.token_hex(3)
    return f"job_{stamp}_{suffix}"


class TranslationService:
    """Pure Python service backing both the MCP server and local CLI/Web UI."""

    def __init__(
        self,
        config: AppConfig | None = None,
        repo: JobRepository | None = None,
        ocr_provider: OCRProvider | None = None,
    ) -> None:
        self.config = config or AppConfig()
        self.config.ensure_dirs()
        if repo is None:
            db = Database(self.config.db_path)
            self.repo = JobRepository(db)
        else:
            self.repo = repo
        self.ocr_provider = ocr_provider

    def inspect_pdf(
        self,
        *,
        pdf_path: str,
        target_lang: str | None = None,
        force_translate: bool = False,
        translate_references: bool = False,
        translate_tables: bool = True,
        translate_captions: bool = True,
        pages: str | None = None,
        output_mode: OutputMode | None = None,
        job_id: str | None = None,
    ) -> InspectPdfOutput:
        """Inspect PDF structure, scanned status, and Tier-1 language translatability."""
        resolved_path = Path(pdf_path).expanduser().resolve()
        norm_target = normalize_lang_code(target_lang or self.config.default_target_lang)
        effective_mode: OutputMode = output_mode or self.config.default_output_mode

        data = inspect_pdf_file(
            resolved_path,
            norm_target,
            force_translate=force_translate,
            target_lang_threshold=self.config.target_lang_skip_threshold,
            scanned_ratio_threshold=self.config.scanned_text_page_ratio_threshold,
        )

        assigned_job_id = job_id or _generate_job_id()
        initial_status: JobStatus = "INSPECTED" if data.needs_translation else "SKIPPED"

        self.repo.create_job(
            job_id=assigned_job_id,
            source_pdf_path=str(resolved_path),
            source_sha256=data.source_sha256,
            target_lang=norm_target,
            output_mode=effective_mode,
            is_scanned=data.is_scanned,
            force_translate=force_translate,
            translate_references=translate_references,
            translate_tables=translate_tables,
            translate_captions=translate_captions,
            pages=pages,
            page_count=data.page_count,
            recommended_engine=data.recommended_engine,
            detected_primary_lang=data.detected_primary_lang,
            target_lang_ratio=data.target_lang_ratio,
            needs_translation=data.needs_translation,
            skip_reason=data.skip_reason,
            warnings=data.warnings,
            status=initial_status,
        )

        return InspectPdfOutput(
            job_id=assigned_job_id,
            page_count=data.page_count,
            is_scanned=data.is_scanned,
            recommended_engine=data.recommended_engine,
            detected_primary_lang=data.detected_primary_lang,
            target_lang_ratio=data.target_lang_ratio,
            needs_translation=data.needs_translation,
            skip_reason=data.skip_reason,
            warnings=data.warnings,
        )

    def extract_ir_and_outline(self, job_id: str) -> ExtractIrOutput:
        """Extract layout IR and outline, or return existing persisted outline on resume."""
        job = self.repo.get_job(job_id)
        if job is None:
            raise ValueError(f"Unknown job_id: {job_id}")

        existing_sections = self.repo.get_sections(job_id)
        ir_path = self.config.job_dir(job_id) / "ir.json"
        if existing_sections and ir_path.is_file():
            return ExtractIrOutput(
                job_id=job_id,
                title=job.title or Path(job.source_pdf_path).stem,
                abstract_sample=job.abstract_sample or "",
                sections=existing_sections,
            )

        ir = extract_document_ir(
            job_id=job_id,
            pdf_path=Path(job.source_pdf_path),
            target_lang=job.target_lang,
            is_scanned=job.is_scanned,
            force_translate=job.force_translate,
            translate_references=job.translate_references,
            translate_tables=job.translate_tables,
            translate_captions=job.translate_captions,
            pages=job.pages,
            section_max_chars=self.config.section_max_chars,
            ocr_provider=self.ocr_provider,
        )

        save_ir(ir, ir_path)

        sec_records = [
            {
                "section_id": sec.section_id,
                "title": sec.title,
                "detected_lang": sec.detected_lang,
                "status": sec.status,
                "skip_reason": sec.skip_reason,
                "chunk_count": len(sec.chunk_ids),
                "estimated_chars": sec.estimated_chars,
            }
            for sec in ir.sections
        ]
        chunk_records = [
            {
                "section_id": chk.section_id,
                "chunk_id": chk.chunk_id,
                "block_type": chk.block_type,
                "source_masked_text": chk.source_masked_text,
                "placeholders": [ph.token for ph in chk.placeholders],
            }
            for chk in ir.chunks
        ]

        self.repo.save_sections_and_chunks(job_id, sec_records, chunk_records)
        self.repo.update_job_outline(job_id, ir.title, ir.abstract_sample)

        persisted_sections = self.repo.get_sections(job_id)
        return ExtractIrOutput(
            job_id=job_id,
            title=ir.title,
            abstract_sample=ir.abstract_sample,
            sections=persisted_sections,
        )

    def get_section_chunks(self, job_id: str, section_id: str) -> GetSectionChunksOutput:
        """Return uncached placeholder-masked chunks and active glossary for a section."""
        job = self.repo.get_job(job_id)
        if job is None:
            raise ValueError(f"Unknown job_id: {job_id}")
        section = self.repo.get_section(job_id, section_id)
        if section is None:
            raise ValueError(f"Unknown section_id '{section_id}' for job '{job_id}'")

        glossary = self.repo.get_glossary(job_id)
        stored_chunks = self.repo.get_section_chunks(job_id, section_id)

        uncached_payloads: list[ChunkPayload] = []
        cached_ids: list[str] = []

        for chk in stored_chunks:
            if chk.from_cache or chk.action is not None:
                cached_ids.append(chk.chunk_id)
                continue

            cache_key = self.repo.compute_cache_key(
                chk.source_masked_text,
                job.target_lang,
                glossary,
            )
            cached_text = self.repo.lookup_translation_cache(cache_key)
            if cached_text is not None:
                self.repo.apply_cached_chunk(job_id, chk.chunk_id, cached_text)
                cached_ids.append(chk.chunk_id)
                continue

            uncached_payloads.append(
                ChunkPayload(
                    chunk_id=chk.chunk_id,
                    block_type=chk.block_type,
                    source_text=chk.source_masked_text,
                    placeholders=chk.placeholders,
                )
            )

        return GetSectionChunksOutput(
            job_id=job_id,
            section_id=section_id,
            glossary=glossary,
            chunks=uncached_payloads,
            cached_chunk_ids=cached_ids,
        )

    def save_translated_section(
        self,
        *,
        job_id: str,
        section_id: str,
        translations: list[ChunkTranslationItem],
        glossary_updates: dict[str, str] | None = None,
    ) -> SaveTranslatedSectionOutput:
        """Strictly validate placeholder integrity and atomically persist section translations."""
        job = self.repo.get_job(job_id)
        if job is None:
            raise ValueError(f"Unknown job_id: {job_id}")
        section = self.repo.get_section(job_id, section_id)
        if section is None:
            raise ValueError(f"Unknown section_id '{section_id}' for job '{job_id}'")

        stored_chunks = self.repo.get_section_chunks(job_id, section_id)
        chunk_by_id = {c.chunk_id: c for c in stored_chunks}

        errors: list[PlaceholderMismatchDetail] = []
        submitted_ids: set[str] = set()

        for item in translations:
            if item.chunk_id in submitted_ids:
                errors.append(
                    PlaceholderMismatchDetail(
                        chunk_id=item.chunk_id,
                        reason="duplicate chunk_id in translations payload",
                    )
                )
                continue
            submitted_ids.add(item.chunk_id)

            stored = chunk_by_id.get(item.chunk_id)
            if stored is None:
                errors.append(
                    PlaceholderMismatchDetail(
                        chunk_id=item.chunk_id,
                        reason="unknown chunk_id for this section",
                    )
                )
                continue

            if item.action == "translate":
                if not item.translated_text.strip():
                    errors.append(
                        PlaceholderMismatchDetail(
                            chunk_id=item.chunk_id,
                            reason="translated_text cannot be empty when action is 'translate'",
                        )
                    )
                    continue
                mismatch = validate_placeholders(
                    stored.placeholders,
                    item.translated_text,
                    chunk_id=item.chunk_id,
                )
                if mismatch is not None:
                    errors.append(mismatch)

        # Ensure every non-cached chunk in the section is accounted for.
        for chk in stored_chunks:
            if chk.chunk_id not in submitted_ids and not (chk.from_cache or chk.action is not None):
                errors.append(
                    PlaceholderMismatchDetail(
                        chunk_id=chk.chunk_id,
                        reason="missing translation entry for chunk in section",
                    )
                )

        if errors:
            return SaveTranslatedSectionOutput(
                status="validation_error",
                section_id=section_id,
                remaining_pending_sections=self.repo.get_pending_section_ids(job_id),
                errors=errors,
            )

        remaining = self.repo.save_section_translations_atomic(
            job_id=job_id,
            section_id=section_id,
            translations=translations,
            glossary_updates=glossary_updates or {},
            target_lang=job.target_lang,
        )

        return SaveTranslatedSectionOutput(
            status="saved",
            section_id=section_id,
            remaining_pending_sections=remaining,
            errors=[],
        )

    def render_translated_pdf(
        self,
        *,
        job_id: str,
        output_mode: OutputMode | None = None,
        output_dir: str | None = None,
    ) -> RenderTranslatedPdfOutput:
        """Reconstruct mono and/or bilingual PDF outputs from persisted IR and translations."""
        job = self.repo.get_job(job_id)
        if job is None:
            raise ValueError(f"Unknown job_id: {job_id}")

        ir_path = self.config.job_dir(job_id) / "ir.json"
        if not ir_path.is_file():
            raise FileNotFoundError(f"Document IR not found for job '{job_id}': {ir_path}")

        ir = load_ir(ir_path)
        effective_mode: OutputMode = output_mode or job.output_mode
        target_output_dir = (
            Path(output_dir).expanduser().resolve()
            if output_dir
            else (self.config.job_dir(job_id) / "output")
        )

        chunk_translations = self.repo.get_all_translated_chunks(job_id)
        outputs, stats = render_pdf_outputs(
            ir=ir,
            chunk_translations=chunk_translations,
            target_lang=job.target_lang,
            output_mode=effective_mode,
            output_dir=target_output_dir,
        )

        # Refresh section-level counts from SQLite for accurate stats.
        status_counts = self.repo.get_section_status_counts(job_id)
        stats = stats.model_copy(
            update={
                "total_sections": sum(status_counts.values()),
                "translated_sections": status_counts["TRANSLATED"],
                "skipped_sections": status_counts["SKIPPED"],
            }
        )

        self.repo.update_job_render_result(job_id, outputs, stats, effective_mode)

        return RenderTranslatedPdfOutput(
            status="completed",
            job_id=job_id,
            outputs=outputs,
            stats=stats,
        )
