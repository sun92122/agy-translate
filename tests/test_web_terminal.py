"""Tests for interactive terminal shortcuts and console controller for `agy-translate web`."""

from __future__ import annotations

import io

from rich.console import Console

from agy_translate.models import JobRecord
from agy_translate.web.terminal import (
    KeyboardShortcutLoop,
    WebConsoleController,
    resolve_browser_url,
)


def _make_sample_job(job_id: str = "job_1", status: str = "COMPLETED") -> JobRecord:
    return JobRecord(
        job_id=job_id,
        source_pdf_path="/tmp/sample_paper.pdf",
        source_sha256="abc123",
        target_lang="zh-TW",
        output_mode="both",
        is_scanned=False,
        force_translate=False,
        translate_references=False,
        translate_tables=True,
        translate_captions=True,
        page_count=10,
        recommended_engine="babeldoc_native",
        detected_primary_lang="en",
        target_lang_ratio=0.0,
        needs_translation=True,
        title="Sample Academic Paper",
        status=status,  # type: ignore[arg-type]
        created_at="2026-12-12T00:00:00Z",
        updated_at="2026-12-12T00:00:00Z",
    )


def test_resolve_browser_url_maps_wildcard_hosts() -> None:
    assert resolve_browser_url("127.0.0.1", 8765) == "http://127.0.0.1:8765"
    assert resolve_browser_url("0.0.0.0", 8765) == "http://127.0.0.1:8765"
    assert resolve_browser_url("::", 9000) == "http://127.0.0.1:9000"


def test_web_console_controller_shortcuts_and_quit_confirmation() -> None:
    buf = io.StringIO()
    test_console = Console(file=buf, force_terminal=False, width=120)
    opened_urls: list[str] = []
    quit_calls: list[bool] = []

    controller = WebConsoleController(
        host="0.0.0.0",
        port=8765,
        console=test_console,
        on_quit=lambda: quit_calls.append(True),
        on_open_url=lambda url: bool(opened_urls.append(url) or True),
        get_active_jobs=lambda: 2,
        get_recent_jobs=lambda: [_make_sample_job()],
    )

    controller.print_banner(shortcuts_enabled=True)
    assert "http://127.0.0.1:8765" in buf.getvalue()

    # o opens resolved browser URL
    assert controller.handle_key("o") is False
    assert opened_urls == ["http://127.0.0.1:8765"]

    # u prints local URL
    assert controller.handle_key("u") is False
    assert "Local:" in buf.getvalue()

    # h displays help table
    assert controller.handle_key("h") is False
    assert "Interactive Web Console Shortcuts" in buf.getvalue()

    # s displays running job count and recent job table
    assert controller.handle_key("s") is False
    out = buf.getvalue()
    assert "Running jobs: 2" in out
    assert "job_1" in out
    assert "Sample Academic Paper" in out

    # c clears and reprints banner
    assert controller.handle_key("c") is False

    # q enters confirmation state with active-job warning; n cancels cleanly
    assert controller.handle_key("q") is False
    assert controller.confirming_quit is True
    assert "2 translation job(s)" in buf.getvalue()
    assert "Stop agy-translate Web UI?" in buf.getvalue()

    assert controller.handle_key("n") is False
    assert controller.confirming_quit is False
    assert quit_calls == []
    assert "Quit cancelled" in buf.getvalue()

    # q followed by Esc also cancels
    assert controller.handle_key("q") is False
    assert controller.handle_key("\x1b") is False
    assert quit_calls == []

    # q followed by y triggers on_quit once
    assert controller.handle_key("q") is False
    assert controller.handle_key("Y") is True
    assert controller.confirming_quit is False
    assert quit_calls == [True]


def test_keyboard_shortcut_loop_skips_non_tty() -> None:
    controller = WebConsoleController(
        host="127.0.0.1",
        port=8765,
        console=Console(file=io.StringIO(), force_terminal=False),
        on_quit=lambda: None,
    )
    loop = KeyboardShortcutLoop(controller, stdin_stream=io.StringIO("o\nq\ny\n"))
    assert loop.is_interactive() is False
    assert loop.start() is False
    loop.stop()
