"""Repository operations for jobs, sections, chunks, glossary, and cache."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from typing import Any

from agy_translate.models import (
    ChunkTranslationItem,
    JobDetailResponse,
    JobRecord,
    JobStatus,
    JobTelemetry,
    OutputMode,
    RenderStats,
    SectionChunkDetail,
    SectionStatus,
    SectionSummary,
)
from agy_translate.storage.db import Database


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


class StoredChunk:
    """Internal chunk record retrieved from SQLite."""

    def __init__(
        self,
        *,
        job_id: str,
        section_id: str,
        chunk_id: str,
        seq_order: int,
        block_type: str,
        source_masked_text: str,
        placeholders: list[str],
        action: str | None,
        translated_text: str | None,
        from_cache: bool,
        content_hash: str,
    ) -> None:
        self.job_id = job_id
        self.section_id = section_id
        self.chunk_id = chunk_id
        self.seq_order = seq_order
        self.block_type = block_type
        self.source_masked_text = source_masked_text
        self.placeholders = placeholders
        self.action = action
        self.translated_text = translated_text
        self.from_cache = from_cache
        self.content_hash = content_hash


class JobRepository:
    """Data-access layer for translation jobs and resumable state."""

    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def _row_to_job(row: sqlite3.Row) -> JobRecord:
        outputs_raw = json.loads(row["outputs_json"]) if row["outputs_json"] else {}
        stats_raw = json.loads(row["stats_json"]) if row["stats_json"] else None
        col_names = set(row.keys())
        telemetry_raw = (
            json.loads(row["telemetry_json"])
            if "telemetry_json" in col_names and row["telemetry_json"]
            else None
        )
        return JobRecord(
            job_id=row["job_id"],
            source_pdf_path=row["source_pdf_path"],
            source_sha256=row["source_sha256"],
            target_lang=row["target_lang"],
            output_mode=row["output_mode"],
            is_scanned=bool(row["is_scanned"]),
            force_translate=bool(row["force_translate"]),
            translate_references=bool(row["translate_references"]),
            translate_tables=bool(row["translate_tables"]),
            translate_captions=bool(row["translate_captions"])
            if "translate_captions" in col_names
            else True,
            pages=row["pages"] if "pages" in col_names else None,
            page_count=int(row["page_count"]),
            recommended_engine=row["recommended_engine"],
            detected_primary_lang=row["detected_primary_lang"],
            target_lang_ratio=float(row["target_lang_ratio"]),
            needs_translation=bool(row["needs_translation"]),
            skip_reason=row["skip_reason"],
            warnings=json.loads(row["warnings_json"]),
            title=row["title"],
            abstract_sample=row["abstract_sample"],
            status=row["status"],
            outputs=outputs_raw,
            stats=RenderStats.model_validate(stats_raw) if stats_raw else None,
            telemetry=(
                JobTelemetry.model_validate(telemetry_raw) if telemetry_raw else JobTelemetry()
            ),
            error_message=row["error_message"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create_job(
        self,
        *,
        job_id: str,
        source_pdf_path: str,
        source_sha256: str,
        target_lang: str,
        output_mode: OutputMode,
        is_scanned: bool,
        force_translate: bool,
        translate_references: bool,
        translate_tables: bool,
        translate_captions: bool = True,
        pages: str | None = None,
        page_count: int,
        recommended_engine: str,
        detected_primary_lang: str | None,
        target_lang_ratio: float,
        needs_translation: bool,
        skip_reason: str | None,
        warnings: list[str],
        status: JobStatus,
    ) -> JobRecord:
        """Insert or replace an inspected job row."""
        now = _utc_now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    job_id, source_pdf_path, source_sha256, target_lang, output_mode,
                    is_scanned, force_translate, translate_references, translate_tables,
                    translate_captions, pages,
                    page_count, recommended_engine, detected_primary_lang, target_lang_ratio,
                    needs_translation, skip_reason, warnings_json, title, abstract_sample,
                    status, outputs_json, stats_json, error_message, created_at, updated_at
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    NULL, NULL, ?, NULL, NULL, NULL, ?, ?
                )
                ON CONFLICT(job_id) DO UPDATE SET
                    source_pdf_path = excluded.source_pdf_path,
                    source_sha256 = excluded.source_sha256,
                    target_lang = excluded.target_lang,
                    output_mode = excluded.output_mode,
                    is_scanned = excluded.is_scanned,
                    force_translate = excluded.force_translate,
                    translate_references = excluded.translate_references,
                    translate_tables = excluded.translate_tables,
                    translate_captions = excluded.translate_captions,
                    pages = excluded.pages,
                    page_count = excluded.page_count,
                    recommended_engine = excluded.recommended_engine,
                    detected_primary_lang = excluded.detected_primary_lang,
                    target_lang_ratio = excluded.target_lang_ratio,
                    needs_translation = excluded.needs_translation,
                    skip_reason = excluded.skip_reason,
                    warnings_json = excluded.warnings_json,
                    status = excluded.status,
                    updated_at = excluded.updated_at
                """,
                (
                    job_id,
                    source_pdf_path,
                    source_sha256,
                    target_lang,
                    output_mode,
                    int(is_scanned),
                    int(force_translate),
                    int(translate_references),
                    int(translate_tables),
                    int(translate_captions),
                    pages,
                    page_count,
                    recommended_engine,
                    detected_primary_lang,
                    target_lang_ratio,
                    int(needs_translation),
                    skip_reason,
                    json.dumps(warnings, ensure_ascii=False),
                    status,
                    now,
                    now,
                ),
            )
        job = self.get_job(job_id)
        assert job is not None
        return job

    def get_job(self, job_id: str) -> JobRecord | None:
        """Fetch a single job by ID."""
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        if row is None:
            return None
        return self._row_to_job(row)

    def list_jobs(self, limit: int = 50) -> list[JobRecord]:
        """List recent jobs ordered by creation timestamp descending."""
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._row_to_job(row) for row in rows]

    def update_job_status(
        self,
        job_id: str,
        status: JobStatus,
        error_message: str | None = None,
    ) -> None:
        """Update job status and optional error message."""
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE jobs
                SET status = ?, error_message = ?, updated_at = ?
                WHERE job_id = ?
                """,
                (status, error_message, _utc_now_iso(), job_id),
            )

    def update_job_telemetry(self, job_id: str, telemetry: JobTelemetry) -> None:
        """Persist updated `agy` runtime telemetry for a job."""
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE jobs
                SET telemetry_json = ?, updated_at = ?
                WHERE job_id = ?
                """,
                (telemetry.model_dump_json(), _utc_now_iso(), job_id),
            )

    def delete_job(self, job_id: str) -> bool:
        """Delete a job and its cascaded sections, chunks, and glossary."""
        with self.db.transaction() as conn:
            cur = conn.execute("DELETE FROM jobs WHERE job_id = ?", (job_id,))
        return cur.rowcount > 0

    def update_job_outline(self, job_id: str, title: str, abstract_sample: str) -> None:
        """Persist extracted title and abstract sample."""
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE jobs
                SET title = ?, abstract_sample = ?, status = 'EXTRACTED', updated_at = ?
                WHERE job_id = ?
                """,
                (title, abstract_sample, _utc_now_iso(), job_id),
            )

    def update_job_render_result(
        self,
        job_id: str,
        outputs: dict[str, str],
        stats: RenderStats,
        output_mode: OutputMode,
    ) -> None:
        """Persist rendered PDF output paths, stats, and mark job COMPLETED."""
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE jobs
                SET outputs_json = ?, stats_json = ?, output_mode = ?,
                    status = 'COMPLETED', error_message = NULL, updated_at = ?
                WHERE job_id = ?
                """,
                (
                    json.dumps(outputs, ensure_ascii=False),
                    stats.model_dump_json(),
                    output_mode,
                    _utc_now_iso(),
                    job_id,
                ),
            )

    def save_sections_and_chunks(
        self,
        job_id: str,
        sections: list[dict[str, Any]],
        chunks: list[dict[str, Any]],
    ) -> None:
        """Atomically persist extracted sections and chunks for a job."""
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM chunks WHERE job_id = ?", (job_id,))
            conn.execute("DELETE FROM sections WHERE job_id = ?", (job_id,))
            for seq, sec in enumerate(sections):
                conn.execute(
                    """
                    INSERT INTO sections (
                        job_id, section_id, seq_order, title, detected_lang,
                        status, skip_reason, chunk_count, estimated_chars
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        job_id,
                        sec["section_id"],
                        seq,
                        sec["title"],
                        sec.get("detected_lang"),
                        sec["status"],
                        sec.get("skip_reason"),
                        sec["chunk_count"],
                        sec["estimated_chars"],
                    ),
                )
            for seq, chk in enumerate(chunks):
                source_text: str = chk["source_masked_text"]
                content_hash = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
                conn.execute(
                    """
                    INSERT INTO chunks (
                        job_id, section_id, chunk_id, seq_order, block_type,
                        source_masked_text, placeholders_json, action,
                        translated_text, from_cache, content_hash
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, 0, ?)
                    """,
                    (
                        job_id,
                        chk["section_id"],
                        chk["chunk_id"],
                        seq,
                        chk["block_type"],
                        source_text,
                        json.dumps(chk["placeholders"], ensure_ascii=False),
                        content_hash,
                    ),
                )

    def get_sections(self, job_id: str) -> list[SectionSummary]:
        """Return ordered section summaries for a job."""
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sections WHERE job_id = ? ORDER BY seq_order ASC",
                (job_id,),
            ).fetchall()
        return [
            SectionSummary(
                section_id=row["section_id"],
                title=row["title"],
                detected_lang=row["detected_lang"],
                status=row["status"],
                skip_reason=row["skip_reason"],
                chunk_count=int(row["chunk_count"]),
                estimated_chars=int(row["estimated_chars"]),
            )
            for row in rows
        ]

    def get_section(self, job_id: str, section_id: str) -> SectionSummary | None:
        """Fetch a single section summary."""
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM sections WHERE job_id = ? AND section_id = ?",
                (job_id, section_id),
            ).fetchone()
        if row is None:
            return None
        return SectionSummary(
            section_id=row["section_id"],
            title=row["title"],
            detected_lang=row["detected_lang"],
            status=row["status"],
            skip_reason=row["skip_reason"],
            chunk_count=int(row["chunk_count"]),
            estimated_chars=int(row["estimated_chars"]),
        )

    def get_section_chunks(self, job_id: str, section_id: str) -> list[StoredChunk]:
        """Fetch ordered chunks belonging to a section."""
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM chunks
                WHERE job_id = ? AND section_id = ?
                ORDER BY seq_order ASC
                """,
                (job_id, section_id),
            ).fetchall()
        return [
            StoredChunk(
                job_id=row["job_id"],
                section_id=row["section_id"],
                chunk_id=row["chunk_id"],
                seq_order=int(row["seq_order"]),
                block_type=row["block_type"],
                source_masked_text=row["source_masked_text"],
                placeholders=json.loads(row["placeholders_json"]),
                action=row["action"],
                translated_text=row["translated_text"],
                from_cache=bool(row["from_cache"]),
                content_hash=row["content_hash"],
            )
            for row in rows
        ]

    def get_pending_section_ids(self, job_id: str) -> list[str]:
        """Return ordered IDs of sections still in PENDING or FAILED status."""
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT section_id FROM sections
                WHERE job_id = ? AND status IN ('PENDING', 'FAILED')
                ORDER BY seq_order ASC
                """,
                (job_id,),
            ).fetchall()
        return [str(row["section_id"]) for row in rows]

    def get_glossary(self, job_id: str) -> dict[str, str]:
        """Return the job glossary mapping source terms to target terms."""
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT source_term, target_term FROM glossary "
                "WHERE job_id = ? ORDER BY source_term",
                (job_id,),
            ).fetchall()
        return {str(row["source_term"]): str(row["target_term"]) for row in rows}

    def upsert_glossary(self, job_id: str, updates: dict[str, str]) -> None:
        """Insert or update glossary terms for a job."""
        if not updates:
            return
        with self.db.transaction() as conn:
            for src, tgt in updates.items():
                conn.execute(
                    """
                    INSERT INTO glossary (job_id, source_term, target_term, notes)
                    VALUES (?, ?, ?, NULL)
                    ON CONFLICT(job_id, source_term) DO UPDATE SET
                        target_term = excluded.target_term
                    """,
                    (job_id, src, tgt),
                )

    @staticmethod
    def compute_cache_key(
        source_masked_text: str,
        target_lang: str,
        glossary: dict[str, str],
    ) -> str:
        """Compute deterministic SHA-256 cache key scoped by source, target_lang, and glossary."""
        canonical_glossary = json.dumps(glossary, sort_keys=True, ensure_ascii=False)
        glossary_hash = hashlib.sha256(canonical_glossary.encode("utf-8")).hexdigest()
        payload = f"{source_masked_text}\x00{target_lang}\x00{glossary_hash}"
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def lookup_translation_cache(self, cache_key: str) -> str | None:
        """Return cached translation text if present."""
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT translated_text FROM translation_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
        return str(row["translated_text"]) if row is not None else None

    def apply_cached_chunk(self, job_id: str, chunk_id: str, translated_text: str) -> None:
        """Mark a chunk as satisfied from translation_cache."""
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE chunks
                SET action = 'translate', translated_text = ?, from_cache = 1
                WHERE job_id = ? AND chunk_id = ?
                """,
                (translated_text, job_id, chunk_id),
            )

    def save_section_translations_atomic(
        self,
        *,
        job_id: str,
        section_id: str,
        translations: list[ChunkTranslationItem],
        glossary_updates: dict[str, str],
        target_lang: str,
    ) -> list[str]:
        """Atomically persist glossary, chunk translations, cache entries, and section state."""
        now = _utc_now_iso()
        with self.db.transaction() as conn:
            for src, tgt in glossary_updates.items():
                conn.execute(
                    """
                    INSERT INTO glossary (job_id, source_term, target_term, notes)
                    VALUES (?, ?, ?, NULL)
                    ON CONFLICT(job_id, source_term) DO UPDATE SET
                        target_term = excluded.target_term
                    """,
                    (job_id, src, tgt),
                )

            glossary_rows = conn.execute(
                "SELECT source_term, target_term FROM glossary "
                "WHERE job_id = ? ORDER BY source_term",
                (job_id,),
            ).fetchall()
            effective_glossary = {
                str(row["source_term"]): str(row["target_term"]) for row in glossary_rows
            }

            chunk_rows = conn.execute(
                "SELECT chunk_id, source_masked_text FROM chunks "
                "WHERE job_id = ? AND section_id = ?",
                (job_id, section_id),
            ).fetchall()
            chunk_sources = {
                str(row["chunk_id"]): str(row["source_masked_text"]) for row in chunk_rows
            }

            for item in translations:
                stored_text = item.translated_text if item.action == "translate" else None
                conn.execute(
                    """
                    UPDATE chunks
                    SET action = ?, translated_text = ?, from_cache = 0
                    WHERE job_id = ? AND section_id = ? AND chunk_id = ?
                    """,
                    (item.action, stored_text, job_id, section_id, item.chunk_id),
                )
                if item.action == "translate" and item.chunk_id in chunk_sources:
                    cache_key = self.compute_cache_key(
                        chunk_sources[item.chunk_id],
                        target_lang,
                        effective_glossary,
                    )
                    conn.execute(
                        """
                        INSERT INTO translation_cache (
                            cache_key, target_lang, translated_text, created_at
                        )
                        VALUES (?, ?, ?, ?)
                        ON CONFLICT(cache_key) DO UPDATE SET
                            translated_text = excluded.translated_text,
                            created_at = excluded.created_at
                        """,
                        (cache_key, target_lang, item.translated_text, now),
                    )

            conn.execute(
                """
                UPDATE sections
                SET status = 'TRANSLATED', skip_reason = NULL
                WHERE job_id = ? AND section_id = ?
                """,
                (job_id, section_id),
            )
            conn.execute(
                """
                UPDATE jobs
                SET status = 'IN_PROGRESS', updated_at = ?
                WHERE job_id = ?
                """,
                (now, job_id),
            )

            pending_rows = conn.execute(
                """
                SELECT section_id FROM sections
                WHERE job_id = ? AND status IN ('PENDING', 'FAILED')
                ORDER BY seq_order ASC
                """,
                (job_id,),
            ).fetchall()
        return [str(row["section_id"]) for row in pending_rows]

    def get_all_translated_chunks(self, job_id: str) -> dict[str, tuple[str, str | None]]:
        """Return mapping of chunk_id -> (action, translated_text) for all saved chunks."""
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT chunk_id, action, translated_text
                FROM chunks
                WHERE job_id = ? AND action IS NOT NULL
                """,
                (job_id,),
            ).fetchall()
        return {str(row["chunk_id"]): (str(row["action"]), row["translated_text"]) for row in rows}

    def get_job_detail(self, job_id: str) -> JobDetailResponse | None:
        """Build a detailed job snapshot for CLI status and Web UI."""
        job = self.get_job(job_id)
        if job is None:
            return None
        sections = self.get_sections(job_id)
        glossary = self.get_glossary(job_id)
        with self.db.connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_chunks,
                    SUM(CASE WHEN action IS NOT NULL THEN 1 ELSE 0 END) AS completed_chunks
                FROM chunks
                WHERE job_id = ?
                """,
                (job_id,),
            ).fetchone()
        total_chunks = int(row["total_chunks"]) if row and row["total_chunks"] else 0
        completed_chunks = int(row["completed_chunks"]) if row and row["completed_chunks"] else 0
        return JobDetailResponse(
            job=job,
            sections=sections,
            glossary=glossary,
            total_chunks=total_chunks,
            completed_chunks=completed_chunks,
        )

    def get_section_status_counts(self, job_id: str) -> dict[SectionStatus, int]:
        """Count sections per status for a job."""
        counts: dict[SectionStatus, int] = {
            "PENDING": 0,
            "SKIPPED": 0,
            "TRANSLATED": 0,
            "FAILED": 0,
        }
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM sections WHERE job_id = ? GROUP BY status",
                (job_id,),
            ).fetchall()
        for row in rows:
            status_key = str(row["status"])
            if status_key == "PENDING":
                counts["PENDING"] = int(row["cnt"])
            elif status_key == "SKIPPED":
                counts["SKIPPED"] = int(row["cnt"])
            elif status_key == "TRANSLATED":
                counts["TRANSLATED"] = int(row["cnt"])
            elif status_key == "FAILED":
                counts["FAILED"] = int(row["cnt"])
        return counts

    def get_section_chunk_details(self, job_id: str, section_id: str) -> list[SectionChunkDetail]:
        """Return ordered chunk details (source masked text + saved translation) for a section."""
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT chunk_id, block_type, source_masked_text, placeholders_json,
                       action, translated_text, from_cache
                FROM chunks
                WHERE job_id = ? AND section_id = ?
                ORDER BY seq_order ASC
                """,
                (job_id, section_id),
            ).fetchall()

        details: list[SectionChunkDetail] = []
        for row in rows:
            raw_ph = json.loads(row["placeholders_json"]) if row["placeholders_json"] else []
            if isinstance(raw_ph, dict):
                placeholders = [str(k) for k in raw_ph]
            elif isinstance(raw_ph, list):
                placeholders = [str(item) for item in raw_ph]
            else:
                placeholders = []
            details.append(
                SectionChunkDetail(
                    chunk_id=str(row["chunk_id"]),
                    block_type=str(row["block_type"]),
                    source_masked_text=str(row["source_masked_text"]),
                    placeholders=placeholders,
                    action=str(row["action"]) if row["action"] is not None else None,
                    translated_text=(
                        str(row["translated_text"]) if row["translated_text"] is not None else None
                    ),
                    from_cache=bool(row["from_cache"]),
                )
            )
        return details
