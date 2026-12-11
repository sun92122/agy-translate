"""Configuration management for agy-translate."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

OutputModeLiteral = Literal["mono", "bilingual", "both"]


def _default_state_dir() -> Path:
    env_home = os.environ.get("AGY_TRANSLATE_HOME")
    if env_home:
        return Path(env_home).expanduser().resolve()
    return (Path.home() / ".agy-translate").resolve()


class AppConfig(BaseModel):
    """Runtime configuration for storage, language gates, and chunking."""

    state_dir: Path = Field(default_factory=_default_state_dir)
    default_target_lang: str = "zh-TW"
    default_output_mode: OutputModeLiteral = "bilingual"
    target_lang_skip_threshold: float = 0.85
    scanned_text_page_ratio_threshold: float = 0.10
    section_max_chars: int = 4000

    @property
    def db_path(self) -> Path:
        """Return the SQLite database file path."""
        return self.state_dir / "state.db"

    @property
    def jobs_dir(self) -> Path:
        """Return the root directory for per-job artifacts."""
        return self.state_dir / "jobs"

    def job_dir(self, job_id: str) -> Path:
        """Return the artifact directory for a specific job."""
        return self.jobs_dir / job_id

    def ensure_dirs(self) -> None:
        """Ensure state and jobs directories exist."""
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
