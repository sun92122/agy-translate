"""Standalone executable entrypoint for double-click Web UI launch or CLI subcommands."""

from __future__ import annotations

import socket
import sys

from agy_translate import cli
from agy_translate.agy_runner import sync_bundled_skill


def find_available_port(
    host: str = "127.0.0.1",
    preferred: int = 8765,
    max_tries: int = 20,
) -> int:
    """Return `preferred` if bindable, else probe subsequent ports up to `max_tries`."""
    for offset in range(max_tries):
        candidate = preferred + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((host, candidate))
                return candidate
            except OSError:
                continue
    return preferred


def main(argv: list[str] | None = None) -> None:
    """Launch Web UI + browser when invoked with no arguments; else dispatch to Typer CLI."""
    sync_bundled_skill()
    args = list(sys.argv[1:]) if argv is None else list(argv)
    if not args:
        port = find_available_port(host="127.0.0.1", preferred=8765)
        cli.web(host="127.0.0.1", port=port, open_browser=True, shortcuts=True)
        return
    cli.main()


if __name__ == "__main__":
    main()
