"""Tests for standalone launcher, frozen resource resolution, and agy fallback discovery."""

from __future__ import annotations

import socket
import sys
from pathlib import Path

from agy_translate import launcher
from agy_translate.agy_runner import AgyRunner, resolve_agy_binary


def test_find_available_port_skips_busy_port() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        busy_port = int(sock.getsockname()[1])
        chosen = launcher.find_available_port("127.0.0.1", preferred=busy_port, max_tries=10)
        assert chosen > busy_port


def test_launcher_main_dispatches_web_vs_cli(monkeypatch) -> None:
    called: dict[str, object] = {}

    def fake_web(**kwargs: object) -> None:
        called["web"] = kwargs

    def fake_cli_main() -> None:
        called["cli"] = True

    monkeypatch.setattr(launcher.cli, "web", fake_web)
    monkeypatch.setattr(launcher.cli, "main", fake_cli_main)
    monkeypatch.setattr(
        launcher, "find_available_port", lambda host="127.0.0.1", preferred=8765: 8799
    )

    launcher.main([])
    assert called["web"] == {
        "host": "127.0.0.1",
        "port": 8799,
        "open_browser": True,
        "shortcuts": True,
    }
    assert "cli" not in called

    called.clear()
    launcher.main(["--help"])
    assert called.get("cli") is True
    assert "web" not in called


def test_default_mcp_command_frozen_vs_source(monkeypatch) -> None:
    monkeypatch.delattr(sys, "frozen", raising=False)
    normal_cmd = AgyRunner.default_mcp_command()
    assert len(normal_cmd) == 1
    assert normal_cmd[0].endswith("agy-translate-mcp")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    frozen_cmd = AgyRunner.default_mcp_command()
    assert frozen_cmd == [str(Path(sys.executable).resolve()), "mcp"]


def test_resolve_agy_binary_fallback_when_not_on_path(monkeypatch, tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    local_bin = fake_home / ".local" / "bin"
    local_bin.mkdir(parents=True)
    fake_agy = local_bin / ("agy.exe" if sys.platform == "win32" else "agy")
    fake_agy.write_text("#!/bin/sh\necho 1.5.29\n", encoding="utf-8")
    if sys.platform != "win32":
        fake_agy.chmod(0o755)

    monkeypatch.setattr("agy_translate.agy_runner.shutil.which", lambda _name: None)
    monkeypatch.setattr(Path, "home", staticmethod(lambda: fake_home))

    # Avoid picking up a real system-wide /opt/homebrew/bin/agy during unit test
    real_is_file = Path.is_file

    def guarded_is_file(self: Path) -> bool:
        if self in {Path("/opt/homebrew/bin/agy"), Path("/usr/local/bin/agy")}:
            return False
        return real_is_file(self)

    monkeypatch.setattr(Path, "is_file", guarded_is_file)

    assert resolve_agy_binary("agy") == str(fake_agy)
    assert resolve_agy_binary("custom-missing") is None
