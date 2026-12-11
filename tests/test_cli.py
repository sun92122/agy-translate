"""Tests for the Typer + Rich CLI commands."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from typer.testing import CliRunner

from agy_translate.agy_runner import AgyRunResult, StreamEvent
from agy_translate.cli import app
from agy_translate.config import AppConfig
from agy_translate.mcp_server.tools import TranslationService
from tests.conftest import make_single_column_english_pdf

runner = CliRunner()


def test_cli_inspect_status_and_setup(tmp_config: AppConfig, tmp_path: Path) -> None:
    pdf_path = make_single_column_english_pdf(tmp_path / "cli_paper.pdf")

    res_inspect = runner.invoke(app, ["inspect", str(pdf_path), "--target-lang", "zh-TW"])
    assert res_inspect.exit_code == 0
    assert "needs_translation" in res_inspect.stdout

    res_status = runner.invoke(app, ["status"])
    assert res_status.exit_code == 0
    assert "cli_paper.pdf" in res_status.stdout

    res_setup = runner.invoke(app, ["setup"])
    assert res_setup.exit_code == 0
    assert "mcp__agy-translate__inspect_pdf" in res_setup.stdout
    assert "mcp__agy-translate__render_translated_pdf" in res_setup.stdout
    assert "--dangerously-skip-permissions" not in res_setup.stdout


def test_cli_translate_and_resume_with_mocked_runner(
    tmp_config: AppConfig,
    tmp_path: Path,
    monkeypatch,
) -> None:
    pdf_path = make_single_column_english_pdf(tmp_path / "run_paper.pdf")
    service = TranslationService(tmp_config)
    insp = service.inspect_pdf(pdf_path=str(pdf_path), target_lang="zh-TW")

    mock_runner = MagicMock()
    mock_runner.is_agy_available.return_value = True
    mock_runner.run.return_value = AgyRunResult(
        exit_code=0,
        status="completed",
        events=[StreamEvent(event_type="result", message="Translated cleanly.")],
        stderr="",
    )
    monkeypatch.setattr("agy_translate.cli._get_runner", lambda: mock_runner)

    res_translate = runner.invoke(app, ["translate", str(pdf_path), "--target-lang", "zh-TW"])
    assert res_translate.exit_code == 0
    assert "Translated cleanly." in res_translate.stdout

    res_resume = runner.invoke(app, ["--resume", insp.job_id])
    assert res_resume.exit_code == 0
    assert mock_runner.run.call_count == 2
