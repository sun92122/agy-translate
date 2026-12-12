"""Interactive single-key terminal controller for `agy-translate web`."""

from __future__ import annotations

import os
import select
import socket
import sys
import threading
import time
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from agy_translate.models import JobRecord


def resolve_browser_url(host: str, port: int) -> str:
    """Return a connectable local browser URL for the bound host/port."""
    normalized = host.strip()
    if normalized in {"0.0.0.0", "::", ""}:
        return f"http://127.0.0.1:{port}"
    if ":" in normalized and not normalized.startswith("["):
        return f"http://[{normalized}]:{port}"
    return f"http://{normalized}:{port}"


def _detect_lan_ip() -> str | None:
    """Best-effort LAN IP detection without emitting external traffic."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        ip = str(sock.getsockname()[0])
        return ip if ip and not ip.startswith("127.") else None
    except OSError:
        return None
    finally:
        sock.close()


class WebConsoleController:
    """State machine and Rich renderer for interactive Web UI terminal shortcuts."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        console: Console,
        on_quit: Callable[[], None],
        on_open_url: Callable[[str], bool] | None = None,
        get_active_jobs: Callable[[], int] | None = None,
        get_recent_jobs: Callable[[], list[JobRecord]] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.browser_url = resolve_browser_url(host, port)
        self.console = console
        self.on_quit = on_quit
        self.on_open_url = on_open_url or webbrowser.open
        self.get_active_jobs = get_active_jobs or (lambda: 0)
        self.get_recent_jobs = get_recent_jobs or (lambda: [])
        self.confirming_quit = False

    def print_banner(self, *, shortcuts_enabled: bool = True) -> None:
        """Print startup URLs and keyboard shortcut hints."""
        lines = [
            f"[bold green]Local:[/bold green]   [link={self.browser_url}]{self.browser_url}[/link]"
        ]
        if self.host.strip() in {"0.0.0.0", "::"}:
            lan_ip = _detect_lan_ip()
            if lan_ip:
                lan_url = f"http://{lan_ip}:{self.port}"
                lines.append(f"[bold cyan]Network:[/bold cyan] [link={lan_url}]{lan_url}[/link]")
        if shortcuts_enabled:
            lines.append(
                "[dim]Shortcuts: [bold]o[/bold] open browser  "
                "[bold]s[/bold] status  [bold]u[/bold] url  "
                "[bold]c[/bold] clear  [bold]h[/bold] help  [bold]q[/bold] quit[/dim]"
            )
        else:
            lines.append(
                "[dim]Shortcuts disabled (non-TTY or --no-shortcuts). Press Ctrl+C to stop.[/dim]"
            )

        self.console.print(
            Panel.fit(
                "\n".join(lines),
                title="[bold]agy-translate Web UI[/bold]",
                border_style="blue",
            )
        )

    def print_help(self) -> None:
        """Render the available keyboard shortcuts table."""
        table = Table(title="Interactive Web Console Shortcuts", show_header=True)
        table.add_column("Key", style="bold cyan", no_wrap=True)
        table.add_column("Action")
        table.add_row("o", "Open Web UI in default browser")
        table.add_row("s", "Show running jobs & recent job statuses")
        table.add_row("u", "Print Local / Network URLs")
        table.add_row("c", "Clear terminal and reprint banner")
        table.add_row("h", "Show this shortcut reference")
        table.add_row("q", "Stop Web UI server (prompts for confirmation)")
        self.console.print(table)

    def print_status(self) -> None:
        """Render active job count and recent job summaries."""
        active = self.get_active_jobs()
        recent = self.get_recent_jobs()
        self.console.print(
            f"[bold]Web UI:[/bold] {self.browser_url}  |  "
            f"[bold]Running jobs:[/bold] [cyan]{active}[/cyan]"
        )
        if not recent:
            self.console.print("[dim]No translation jobs recorded yet.[/dim]")
            return

        table = Table(show_header=True)
        table.add_column("Job ID", style="cyan", no_wrap=True)
        table.add_column("Status")
        table.add_column("Target")
        table.add_column("Pages", justify="right")
        table.add_column("Document")
        for job in recent:
            doc_label = job.title or Path(job.source_pdf_path).name
            table.add_row(
                job.job_id,
                job.status,
                job.target_lang,
                str(job.page_count),
                doc_label,
            )
        self.console.print(table)

    def handle_key(self, key: str) -> bool:
        """Process one single-key press; return True only when quit is confirmed."""
        if not key:
            return False

        if self.confirming_quit:
            self.confirming_quit = False
            if key.lower() == "y":
                self.console.print("[yellow]Stopping agy-translate Web UI...[/yellow]")
                self.on_quit()
                return True
            self.console.print("[dim]Quit cancelled. Server keeps running.[/dim]")
            return False

        lower = key.lower()
        if lower == "o":
            self.console.print(f"[cyan]Opening browser at {self.browser_url}...[/cyan]")
            self.on_open_url(self.browser_url)
        elif lower == "u":
            self.console.print(f"[bold green]Local:[/bold green] {self.browser_url}")
            if self.host.strip() in {"0.0.0.0", "::"}:
                lan_ip = _detect_lan_ip()
                if lan_ip:
                    self.console.print(
                        f"[bold cyan]Network:[/bold cyan] http://{lan_ip}:{self.port}"
                    )
        elif lower == "s":
            self.print_status()
        elif lower == "c":
            self.console.clear()
            self.print_banner(shortcuts_enabled=True)
        elif lower in {"h", "?"}:
            self.print_help()
        elif lower == "q":
            self.confirming_quit = True
            active = self.get_active_jobs()
            if active > 0:
                self.console.print(
                    f"[bold yellow]Warning:[/bold yellow] {active} translation job(s) "
                    "are currently running!"
                )
            self.console.print(
                "[bold yellow]Stop agy-translate Web UI?[/bold yellow] Press [bold]y[/bold] to "
                "confirm, or [bold]n[/bold] / [bold]Esc[/bold] to cancel [y/N]:"
            )

        return False


class KeyboardShortcutLoop:
    """Cross-platform non-blocking single-key reader for interactive terminals."""

    def __init__(
        self,
        controller: WebConsoleController,
        *,
        stdin_stream: TextIO | None = None,
    ) -> None:
        self.controller = controller
        self._stdin = sys.stdin if stdin_stream is None else stdin_stream
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def is_interactive(self) -> bool:
        """Return True when attached to a readable interactive TTY."""
        stream = self._stdin
        if stream is None:
            return False
        try:
            return bool(hasattr(stream, "isatty") and stream.isatty())
        except ValueError:
            return False

    def start(self) -> bool:
        """Start listening for single-key shortcuts in a background daemon thread."""
        if not self.is_interactive():
            return False
        if self._thread is not None and self._thread.is_alive():
            return True
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="agy-web-shortcuts",
            daemon=True,
        )
        self._thread.start()
        return True

    def stop(self) -> None:
        """Signal the keyboard thread to stop and wait briefly for cleanup."""
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._thread = None

    def _run_loop(self) -> None:
        if sys.platform == "win32":
            self._run_windows_loop()
        else:
            self._run_posix_loop()

    def _run_windows_loop(self) -> None:
        if sys.platform != "win32":  # pragma: no cover
            return
        import msvcrt

        while not self._stop_event.is_set():
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                if ch in {"\x00", "\xe0"}:
                    if msvcrt.kbhit():
                        msvcrt.getwch()
                    continue
                if self.controller.handle_key(ch):
                    self._stop_event.set()
                    break
            time.sleep(0.15)

    def _run_posix_loop(self) -> None:
        import termios
        import tty

        try:
            fd = self._stdin.fileno()
        except (AttributeError, OSError, ValueError):
            return

        try:
            old_settings = termios.tcgetattr(fd)
        except termios.error:
            return

        try:
            tty.setcbreak(fd)
            while not self._stop_event.is_set():
                try:
                    readable, _, _ = select.select([fd], [], [], 0.2)
                except (OSError, ValueError):
                    break
                if not readable:
                    continue
                raw = os.read(fd, 1)
                if not raw:
                    break
                ch = raw.decode("utf-8", errors="ignore")
                if self.controller.handle_key(ch):
                    self._stop_event.set()
                    break
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
