# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for single-file standalone `agy-translate` releases."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent

datas = [
    (str(ROOT / "src" / "agy_translate" / "web" / "static"), "agy_translate/web/static"),
    (str(ROOT / ".gemini" / "skills" / "paper-translator" / "SKILL.md"), "skills/paper-translator"),
]
datas += collect_data_files("lingua")

hiddenimports = [
    "agy_translate.cli",
    "agy_translate.mcp_server.server",
    "agy_translate.web.app",
    "agy_translate.web.terminal",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
]
hiddenimports += collect_submodules("mcp")

a = Analysis(
    [str(ROOT / "src" / "agy_translate" / "launcher.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="agy-translate",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
)
