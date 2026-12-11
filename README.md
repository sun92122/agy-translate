# agy-translate

English | [繁體中文](docs/README_zh.md)

**agy-translate** is a local, layout-preserving academic PDF translation tool powered by **Google Antigravity Harness (`agy`)** and Gemini models. It extracts text from research papers, automatically determines what needs to be translated, and generates monolingual or bilingual PDFs while keeping original multi-column layouts, figures, tables, and mathematical formulas intact.

> **Project Status**: Core Phase 1 & Phase 2 implementation complete (MCP Server, Hybrid PDF IR engine + OCR fallback, two-tier translatability gate, Rich CLI, SQLite resumption/cache, and Local FastAPI Web UI).

## Key Features

- **Layout-Preserving Hybrid Engine**: Preserves multi-column layouts, vector figures, inline/display math, and page alignment—with automatic **OCR fallback** (`rapidocr-onnxruntime` / Tesseract) for scanned, image-only PDFs and optional BabelDOC support.
- **Smart Translatability Detection**: Automatically checks whether a paper or section is already in your target language (`>= 85%` threshold) to skip unnecessary translation, while protecting math formulas, code blocks, URLs, DOIs, citations (`{vN}` placeholders), and optional references.
- **Antigravity ToS-Compliant**: Runs entirely through the unmodified official `agy` CLI using a local MCP Server and `.gemini/skills/paper-translator/SKILL.md`—never extracting OAuth tokens or using `agy` as a raw model proxy.
- **CLI & Local Web UI**: Supports both terminal workflows (`agy-translate`) and a local FastAPI browser interface with drag-and-drop PDF upload, live SSE progress streaming, glossary inspection, and side-by-side bilingual preview.
- **Consistent Terminology & Resumable Jobs**: Builds a paper-wide glossary before translating and persists section progress and translation cache locally in SQLite (`~/.agy-translate/state.db`) so long papers resume cleanly after interruptions or quota limits.

## Prerequisites

- **Python** 3.11+ (managed with `uv`)
- **Google Antigravity CLI (`agy`)** installed on `PATH` and signed in locally (`agy` or `agy acp --login`)
- macOS, Linux, or Windows (WSL2)

## Installation

```bash
git clone https://github.com/sun92122/agy-translate.git
cd agy-translate
uv sync
```

Optional extras:

```bash
# Local RapidOCR support for scanned PDFs without system Tesseract
uv sync --extra ocr

# Optional BabelDOC layout backend
uv sync --extra babeldoc
```

## Antigravity MCP & Scoped Permissions Setup

Generate your local MCP configuration and least-privilege `permissions.allow` ruleset:

```bash
uv run agy-translate setup
```

Add the printed `mcpServers` block and scoped `permissions.allow` list (whitelisting only `inspect_pdf`, `extract_ir_and_outline`, `get_section_chunks`, `save_translated_section`, and `render_translated_pdf`) to your Antigravity configuration. Never bypass permission scoping with unrestricted skip flags.

## Quick Start

### 1. Pre-flight Inspection (Local, No Quota Used)

```bash
uv run agy-translate inspect path/to/paper.pdf --target-lang zh-TW
```

### 2. Translate via `agy` CLI

```bash
# Side-by-side bilingual PDF (default target: zh-TW)
uv run agy-translate translate path/to/paper.pdf --target-lang zh-TW --output-mode bilingual

# Monolingual or both outputs
uv run agy-translate translate path/to/paper.pdf -t ja -m both -o ./output
```

### 3. Check Status & Resume Interrupted Jobs

```bash
uv run agy-translate status
uv run agy-translate --resume <job_id>
```

### 4. Local Web UI

```bash
uv run agy-translate web --port 8765
```

Open `http://127.0.0.1:8765` in your browser to upload PDFs, monitor live SSE translation progress, inspect the domain glossary, and compare original vs. translated PDFs side by side.

## Roadmap

- **Phase 1 — Core MVP** *(Implemented)*
  - Local `agy-translate` MCP Server (5 deterministic tools) and `paper-translator` Skill
  - Layout-preserving PDF IR parsing and adaptive font-scaling reconstruction
  - Two-tier translatability detection (document/section language check + `{vN}` formula masking)
  - Typer + Rich CLI entry point with configurable target language (default `zh-TW`)
- **Phase 2 — Quality & Local Web UI** *(Implemented)*
  - Cross-column / cross-page paragraph stitching and two-pass domain glossary consistency
  - Local FastAPI Web UI (drag-and-drop upload, SSE progress streaming, dual-pane PDF preview)
  - SQLite translation cache and job resumption (`--resume <job_id>`)
- **Phase 3 — Scanned PDFs & Power Workflows**
  - Automatic scanned-PDF detection and OCR fallback overlay mode *(Implemented)*
  - Batch folder translation & direct arXiv ID download
  - Zotero workflow integration & optional enterprise SDK backend (`antigravity-sdk-python`)

## Documentation

- [AGENTS.md](AGENTS.md) — Coding standards, Antigravity ToS guardrails, and verification workflow
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — System architecture, hybrid PDF pipeline, and state persistence
- [docs/MCP_SPEC.md](docs/MCP_SPEC.md) — Exact JSON schemas for the 5 local MCP tools
- [.gemini/skills/paper-translator/SKILL.md](.gemini/skills/paper-translator/SKILL.md) — Agent workflow instructions loaded by `agy`

## Repository & License

- **GitHub**: [https://github.com/sun92122/agy-translate](https://github.com/sun92122/agy-translate)
- **License**: Released under the [MIT License](LICENSE).

> **Terms of Service Notice**: This tool is designed for personal local use with your own authenticated official Antigravity CLI (`agy`). Do not share personal Antigravity credentials or deploy personal subscriptions as a multi-user service.
