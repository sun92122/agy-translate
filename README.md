# agy-translate

English | [繁體中文](docs/README_zh.md)

**agy-translate** is a local, layout-preserving academic PDF translation tool powered by **Google Antigravity Harness (`agy`)** and Gemini models. It extracts text from research papers, automatically determines what needs to be translated, and generates monolingual or bilingual PDFs while keeping original multi-column layouts, figures, tables, and mathematical formulas intact.

> **Project Status**: Phases 1, 2, and 3 implemented and verified end-to-end with live `agy` CLI (MCP Server, Hybrid PDF IR engine + OCR fallback, IEEE/Elsevier layout handling, two-tier translatability gate, Rich CLI, SQLite resumption/cache, Local FastAPI Web UI, batch folder queue, arXiv download, Zotero integration, and optional Enterprise SDK backend).

## Key Features

- **Layout-Preserving Hybrid Engine**: Preserves multi-column layouts, IEEE drop-caps & Roman headings, Elsevier spaced headings, vector figures, inline/display math, and page alignment—with automatic **OCR fallback** (`rapidocr-onnxruntime` / Tesseract) for scanned, image-only PDFs and optional BabelDOC support.
- **Smart Translatability Detection**: Automatically checks whether a paper or section is already in your target language (`>= 85%` threshold) to skip unnecessary translation, while protecting math formulas, code blocks, URLs, DOIs, citations (`{vN}` placeholders), and fine-grained toggles for references, tables, captions, and page ranges.
- **Antigravity ToS-Compliant**: Runs entirely through the unmodified official `agy` CLI using a local MCP Server, `.agents/skills.json` / `.gemini/skills/paper-translator/SKILL.md`, and scoped `--settings` permissions (`mcp(agy-translate/<tool>)`)—never extracting OAuth tokens or using `agy` as a raw model proxy.
- **CLI & Local Web UI**: Supports both terminal workflows (`agy-translate`) and a local FastAPI browser interface with multi-PDF drag-and-drop upload, direct arXiv fetch, live SSE progress streaming, glossary inspection, and side-by-side bilingual preview.
- **Consistent Terminology & Resumable Jobs**: Builds a paper-wide glossary before translating and persists section progress and translation cache locally in SQLite (`~/.agy-translate/state.db`) so long papers resume cleanly after interruptions or quota limits.

## Prerequisites

- **Python** 3.11+ (managed with `uv`)
- **Google Antigravity CLI (`agy`)** installed on `PATH` and signed in locally (`agy` or `agy login`)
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

# Optional Enterprise SDK backend (google-antigravity)
uv sync --extra enterprise
```

## Antigravity MCP & Scoped Permissions Setup

Automatically register the local `agy-translate` MCP server with `agy` and inspect the scoped `permissions.allow` ruleset:

```bash
uv run agy-translate setup --register
```

This registers `agy-translate` via `agy mcp add` and displays the scoped `permissions.allow` JSON (`mcp(agy-translate/inspect_pdf)`, `mcp(agy-translate/extract_ir_and_outline)`, `mcp(agy-translate/get_section_chunks)`, `mcp(agy-translate/save_translated_section)`, `mcp(agy-translate/render_translated_pdf)`). Never bypass permission scoping with unrestricted skip flags.

## Quick Start

### 1. Pre-flight Inspection (Local, No Quota Used)

```bash
uv run agy-translate inspect path/to/paper.pdf --target-lang zh-TW
```

### 2. Translate via `agy` CLI

```bash
# Side-by-side bilingual PDF (default target: zh-TW)
uv run agy-translate translate path/to/paper.pdf --target-lang zh-TW --output-mode bilingual

# Monolingual + bilingual outputs for pages 1-3, skipping captions
uv run agy-translate translate path/to/paper.pdf -t zh-TW -m both --pages 1-3 --no-translate-captions -o ./output

# Optional enterprise SDK backend (requires `uv sync --extra enterprise`)
uv run agy-translate translate path/to/paper.pdf --backend sdk
```

### 3. Direct arXiv, Batch Folder & Zotero Workflows

```bash
# Download and translate directly by arXiv ID or URL
uv run agy-translate arxiv 1706.03762 --target-lang zh-TW --output-mode bilingual
uv run agy-translate translate https://arxiv.org/abs/2310.06825 -t zh-TW

# Batch-translate an entire folder of papers (auto-skips target-lang PDFs & halts cleanly on quota limits)
uv run agy-translate batch ./papers --recursive --target-lang zh-TW --output-dir ./translated

# Query and translate papers from your local Zotero library
uv run agy-translate zotero list --collection "LLM-Papers"
uv run agy-translate zotero translate --key ATTKEY01 --target-lang zh-TW
```

### 4. Check Status & Resume Interrupted Jobs

```bash
uv run agy-translate status
uv run agy-translate --resume <job_id>
```

### 5. Local Web UI

```bash
uv run agy-translate web --port 8765
```

Open `http://127.0.0.1:8765` in your browser to upload single or multiple PDFs, fetch papers by arXiv ID/URL, filter pages or captions, monitor live SSE translation progress, inspect the domain glossary, and compare original vs. translated PDFs side by side.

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
- **Phase 3 — Scanned PDFs & Power Workflows** *(Implemented)*
  - Automatic scanned-PDF detection and OCR fallback overlay mode
  - Batch folder translation & multi-PDF Web UI queue
  - Direct arXiv ID/URL download & translation (CLI + Web UI)
  - Fine-grained toggles for references, tables, figure/table captions, and page ranges
  - Local Zotero library query, translation, and sidecar indexing
  - Optional enterprise SDK backend (`google-antigravity` via `--backend sdk`)

## Documentation

- [AGENTS.md](AGENTS.md) — Coding standards, Antigravity ToS guardrails, and verification workflow
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — System architecture, hybrid PDF pipeline, and state persistence
- [docs/MCP_SPEC.md](docs/MCP_SPEC.md) — Exact JSON schemas for the 5 local MCP tools
- [.gemini/skills/paper-translator/SKILL.md](.gemini/skills/paper-translator/SKILL.md) — Agent workflow instructions loaded by `agy`

## Repository & License

- **GitHub**: [https://github.com/sun92122/agy-translate](https://github.com/sun92122/agy-translate)
- **License**: Released under the [MIT License](LICENSE).

> **Terms of Service Notice**: This tool is designed for personal local use with your own authenticated official Antigravity CLI (`agy`). Do not share personal Antigravity credentials or deploy personal subscriptions as a multi-user service.
