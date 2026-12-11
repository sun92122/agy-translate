"""Tests for SQLite persistence, atomic transactions, cache, and resumption."""

from __future__ import annotations

import pytest

from agy_translate.config import AppConfig
from agy_translate.models import ChunkTranslationItem
from agy_translate.storage.db import Database
from agy_translate.storage.repository import JobRepository


def test_sqlite_job_resumption_and_translation_cache(tmp_config: AppConfig) -> None:
    db = Database(tmp_config.db_path)
    repo = JobRepository(db)

    repo.create_job(
        job_id="job_test_001",
        source_pdf_path="/tmp/paper.pdf",
        source_sha256="abc123",
        target_lang="zh-TW",
        output_mode="bilingual",
        is_scanned=False,
        force_translate=False,
        translate_references=False,
        translate_tables=True,
        page_count=2,
        recommended_engine="babeldoc_native",
        detected_primary_lang="en",
        target_lang_ratio=0.0,
        needs_translation=True,
        skip_reason=None,
        warnings=[],
        status="INSPECTED",
    )

    repo.save_sections_and_chunks(
        "job_test_001",
        sections=[
            {
                "section_id": "sec_00",
                "title": "Introduction",
                "detected_lang": "en",
                "status": "PENDING",
                "skip_reason": None,
                "chunk_count": 1,
                "estimated_chars": 40,
            },
            {
                "section_id": "sec_01",
                "title": "Method",
                "detected_lang": "en",
                "status": "PENDING",
                "skip_reason": None,
                "chunk_count": 1,
                "estimated_chars": 45,
            },
        ],
        chunks=[
            {
                "section_id": "sec_00",
                "chunk_id": "chk_0000",
                "block_type": "paragraph",
                "source_masked_text": "Attention is useful {v0}.",
                "placeholders": ["{v0}"],
            },
            {
                "section_id": "sec_01",
                "chunk_id": "chk_0001",
                "block_type": "paragraph",
                "source_masked_text": "We train the model.",
                "placeholders": [],
            },
        ],
    )

    assert repo.get_pending_section_ids("job_test_001") == ["sec_00", "sec_01"]

    remaining = repo.save_section_translations_atomic(
        job_id="job_test_001",
        section_id="sec_00",
        translations=[
            ChunkTranslationItem(
                chunk_id="chk_0000",
                action="translate",
                translated_text="注意力機制非常有用 {v0}。",
            )
        ],
        glossary_updates={"Attention": "注意力機制"},
        target_lang="zh-TW",
    )
    assert remaining == ["sec_01"]
    assert repo.get_glossary("job_test_001") == {"Attention": "注意力機制"}

    cache_key = repo.compute_cache_key(
        "Attention is useful {v0}.",
        "zh-TW",
        {"Attention": "注意力機制"},
    )
    assert repo.lookup_translation_cache(cache_key) == "注意力機制非常有用 {v0}。"

    detail = repo.get_job_detail("job_test_001")
    assert detail is not None
    assert detail.completed_chunks == 1
    assert detail.total_chunks == 2


def test_transaction_rollback_on_exception(tmp_config: AppConfig) -> None:
    db = Database(tmp_config.db_path)
    repo = JobRepository(db)

    with pytest.raises(RuntimeError), db.transaction() as conn:
        conn.execute(
            """
            INSERT INTO translation_cache (cache_key, target_lang, translated_text, created_at)
            VALUES ('k1', 'zh-TW', 'hello', '2026-01-01T00:00:00Z')
            """
        )
        raise RuntimeError("boom")

    assert repo.lookup_translation_cache("k1") is None
