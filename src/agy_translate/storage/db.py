"""SQLite database connection and schema management."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    source_pdf_path TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    target_lang TEXT NOT NULL,
    output_mode TEXT NOT NULL,
    is_scanned INTEGER NOT NULL,
    force_translate INTEGER NOT NULL,
    translate_references INTEGER NOT NULL,
    translate_tables INTEGER NOT NULL,
    translate_captions INTEGER NOT NULL DEFAULT 1,
    pages TEXT,
    page_count INTEGER NOT NULL,
    recommended_engine TEXT NOT NULL,
    detected_primary_lang TEXT,
    target_lang_ratio REAL NOT NULL,
    needs_translation INTEGER NOT NULL,
    skip_reason TEXT,
    warnings_json TEXT NOT NULL,
    title TEXT,
    abstract_sample TEXT,
    status TEXT NOT NULL,
    outputs_json TEXT,
    stats_json TEXT,
    telemetry_json TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sections (
    job_id TEXT NOT NULL,
    section_id TEXT NOT NULL,
    seq_order INTEGER NOT NULL,
    title TEXT NOT NULL,
    detected_lang TEXT,
    status TEXT NOT NULL,
    skip_reason TEXT,
    chunk_count INTEGER NOT NULL,
    estimated_chars INTEGER NOT NULL,
    PRIMARY KEY (job_id, section_id),
    FOREIGN KEY (job_id) REFERENCES jobs(job_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS chunks (
    job_id TEXT NOT NULL,
    section_id TEXT NOT NULL,
    chunk_id TEXT NOT NULL,
    seq_order INTEGER NOT NULL,
    block_type TEXT NOT NULL,
    source_masked_text TEXT NOT NULL,
    placeholders_json TEXT NOT NULL,
    action TEXT,
    translated_text TEXT,
    from_cache INTEGER NOT NULL DEFAULT 0,
    content_hash TEXT NOT NULL,
    PRIMARY KEY (job_id, chunk_id),
    FOREIGN KEY (job_id, section_id) REFERENCES sections(job_id, section_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS glossary (
    job_id TEXT NOT NULL,
    source_term TEXT NOT NULL,
    target_term TEXT NOT NULL,
    notes TEXT,
    PRIMARY KEY (job_id, source_term),
    FOREIGN KEY (job_id) REFERENCES jobs(job_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS translation_cache (
    cache_key TEXT PRIMARY KEY,
    target_lang TEXT NOT NULL,
    translated_text TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sections_job_order ON sections(job_id, seq_order);
CREATE INDEX IF NOT EXISTS idx_chunks_section_order ON chunks(job_id, section_id, seq_order);
"""


class Database:
    """Thread-safe SQLite database wrapper with WAL mode and atomic transactions."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def connect(self) -> sqlite3.Connection:
        """Open a configured SQLite connection."""
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def initialize(self) -> None:
        """Create tables and indexes if they do not exist, migrating columns idempotently."""
        with self.transaction() as conn:
            conn.executescript(_SCHEMA_SQL)
            cols = {str(row["name"]) for row in conn.execute("PRAGMA table_info(jobs)").fetchall()}
            if "translate_captions" not in cols:
                conn.execute(
                    "ALTER TABLE jobs ADD COLUMN translate_captions INTEGER NOT NULL DEFAULT 1"
                )
            if "pages" not in cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN pages TEXT")
            if "telemetry_json" not in cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN telemetry_json TEXT")

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Execute statements inside an atomic SQLite transaction."""
        conn = self.connect()
        try:
            conn.execute("BEGIN;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
