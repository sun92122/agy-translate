# agy-translate

English | [繁體中文](docs/README_zh.md)

**agy-translate** is a local, layout-preserving academic PDF translation tool powered by **Google Antigravity Harness (`agy`)** and Gemini models. It extracts text from research papers, automatically determines what needs to be translated, and generates monolingual or bilingual PDFs while keeping original multi-column layouts, figures, tables, and mathematical formulas intact.

> **Project Status**: Architecture & specification complete; MVP implementation is underway. See the [Roadmap](#roadmap) below and the [Documentation](#documentation) section for technical details.

## Key Features

- **Layout-Preserving Hybrid Engine**: Uses **BabelDOC** in-place reconstruction by default to keep original two-column layouts, vector figures, inline/display math, and page alignment—with automatic **OCR fallback** for scanned, image-only PDFs.
- **Smart Translatability Detection**: Automatically checks whether a paper or section is already in your target language to skip unnecessary translation, while protecting math formulas, code blocks, URLs, and optional references.
- **Antigravity ToS-Compliant**: Runs entirely through the unmodified official `agy` CLI using a local MCP Server and Skill—never extracting OAuth tokens or using `agy` as a raw model proxy.
- **CLI & Local Web UI**: Planned support for both terminal workflows and a local browser interface with drag-and-drop PDF upload, live progress tracking, and side-by-side bilingual preview.
- **Consistent Terminology & Resumable Jobs**: Builds a paper-wide glossary before translating and persists section progress locally in SQLite so long papers can resume cleanly after interruptions or quota limits.

## Prerequisites

- **Python** 3.11+ (managed with `uv`)
- **Google Antigravity CLI (`agy`)** installed on `PATH` and signed in locally (`agy` or `agy acp --login`)
- macOS, Linux, or Windows (WSL2)

## Roadmap

- **Phase 1 — Core MVP**
  - Local `agy-translate` MCP Server (5 deterministic tools) and `paper-translator` Skill
  - Native digital PDF layout parsing and in-place reconstruction via BabelDOC
  - Two-tier translatability detection (document/section language check + `{vN}` formula masking)
  - Basic CLI entry point with configurable default target language (e.g., `zh-TW`)
- **Phase 2 — Quality & Local Web UI**
  - Cross-column / cross-page paragraph stitching and two-pass domain glossary consistency
  - Local Web UI (drag-and-drop upload, live streaming progress, synchronized bilingual PDF preview)
  - SQLite translation cache and job resumption (`--resume <job_id>`)
- **Phase 3 — Scanned PDFs & Power Workflows**
  - Automatic scanned-PDF detection and OCR fallback overlay mode
  - **Batch folder translation**: translate an entire directory of papers in a single queue
  - **Direct arXiv ID download & translation**: pass an arXiv ID or URL to fetch and translate automatically
  - Fine-grained toggles for references, figure captions, and table cells
  - **Zotero** workflow integration for seamless academic library translation
  - Optional enterprise backend via `antigravity-sdk-python` (Gemini API Key / Vertex AI)

## Documentation

For contributors and AI coding agents, detailed engineering specifications are available in:

- [AGENTS.md](AGENTS.md) — Coding standards, Antigravity ToS guardrails, and verification workflow
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — System architecture, hybrid PDF pipeline, and state persistence
- [docs/MCP_SPEC.md](docs/MCP_SPEC.md) — Exact JSON schemas for the 5 local MCP tools
- [.gemini/skills/paper-translator/SKILL.md](.gemini/skills/paper-translator/SKILL.md) — Agent workflow instructions loaded by `agy`

## Repository & License

- **GitHub**: [https://github.com/sun92122/agy-translate](https://github.com/sun92122/agy-translate)
- **License**: Released under the [MIT License](LICENSE).

> **Terms of Service Notice**: This tool is designed for personal local use with your own authenticated official Antigravity CLI (`agy`). Do not share personal Antigravity credentials or deploy personal subscriptions as a multi-user service.
