# AGENTS.md — Developer & AI Coding Agent Guide

This document defines the architecture boundaries, Terms of Service (ToS) compliance guardrails, coding standards, and verification workflows for **agy-translate**. Every contributor and AI coding agent (Antigravity, Claude Code, Codex, etc.) working in this repository must follow these rules.

## 1. Project Mission

Build **agy-translate**: a local, layout-preserving academic PDF translation tool (CLI + local Web UI) powered by **Google Antigravity Harness (`agy`)** and Gemini models.

Core requirements:
1. Extract text from academic PDFs while preserving multi-column layout, figures, tables, and inline/display mathematical formulas.
2. Determine **whether translation is needed** at both the document/section level (language detection) and element level (formulas, code, metadata, optional references).
3. Translate into the user's requested target language using Gemini via the **unmodified official `agy` runtime**.
4. Reconstruct the output PDF (mono or bilingual) matching the original layout via a **Hybrid Engine**: BabelDOC in-place IR rendering by default, with OCR fallback for scanned PDFs.

## 2. Hard Compliance Guardrails (Google Antigravity ToS)

Violating these rules risks Antigravity access suspension and is strictly forbidden in this codebase:

- **NEVER** extract, read, copy, or replay Antigravity OAuth tokens or credentials outside the official `agy` runtime.
- **NEVER** modify, patch, or hook into the `agy` binary or internal runtime.
- **NEVER** repurpose `agy` as a **raw model proxy** or per-sentence inference backend for an external loop (e.g., do NOT write a BabelDOC `Translator` subclass that spawns `agy -p` once per paragraph or exposes an OpenAI-compatible HTTP proxy backed by `agy`).
- **NEVER** default to `--dangerously-skip-permissions` in production scripts or user docs. Always instruct users to configure scoped `permissions.allow` rules for the `agy-translate` MCP tools only.
- **ALWAYS** use the **Antigravity-First pattern**: invoke unmodified `agy` (`agy -p` / `--output-format stream-json` or `agy acp`) with a high-level task, letting `agy` drive the agentic loop using `.gemini/skills/paper-translator/SKILL.md` and the local `agy-translate` MCP Server.

## 3. Tech Stack & Conventions

- **Language**: Python 3.11+
- **Package Manager**: `uv` (`pyproject.toml`, `uv.lock`)
- **MCP Server**: `mcp` / `FastMCP` over stdio
- **PDF Engine**: Hybrid — `BabelDOC` (primary IR & adaptive typesetting kernel) + `PyMuPDF` (`fitz`) + OCR fallback (`--ocr-mode=auto` / `PaddleOCR` or `MinerU` for scanned pages)
- **Language Detection**: `lingua-py` (preferred for short academic segments) or `fasttext-langdetect`
- **Web UI**: `FastAPI` backend + lightweight local Web UI (drag-and-drop PDF upload, SSE/WebSocket progress streaming from `agy --output-format stream-json`, side-by-side bilingual PDF preview)
- **Persistence**: Local SQLite (`jobs`, `sections`, `glossary`, `translation_cache`) for resumability across quota limits or interruptions
- **Code Style & Quality**:
  - Format & lint with `ruff` (`ruff check .`, `ruff format --check .`)
  - Type-check with `mypy` or `pyright` (strict typing on all MCP tool inputs/outputs using Pydantic v2 models)
  - All file paths must use `pathlib.Path`; never hardcode OS-specific separators or user home directories.

## 4. Repository Layout

```text
.gemini/skills/paper-translator/SKILL.md  # Agent workflow instructions loaded by agy
docs/ARCHITECTURE.md                      # System design, hybrid pipeline, state machine
docs/MCP_SPEC.md                          # Exact JSON schemas for the 5 MCP tools
src/agy_translate/
  cli.py                                  # Typer/Click CLI invoking agy headless stream-json
  agy_runner.py                           # Subprocess lifecycle, NDJSON parser, quota/429 handling
  mcp_server/                             # FastMCP server exposing the 5 deterministic tools
  pdf_engine/                             # BabelDOC wrapper, IR serializer, OCR fallback, font subsetting
  translatability/                        # Two-tier gate: language detection + formula/code masking
  storage/                                # SQLite repository for jobs, chunks, glossary, cache
  web/                                    # Local FastAPI server & bilingual preview UI
tests/                                    # Unit tests (pytest) + fixture PDFs
```

## 5. Architecture & Contract Rules

1. **Keep MCP Payloads Lean**: Never dump raw PDF character coordinates, bounding boxes, or binary streams into MCP tool responses. Store full IR in local SQLite/disk keyed by `job_id`, and return only section-level masked text chunks and concise metadata to `agy`.
2. **Strict Placeholder Integrity**: Inline formulas, citations, and non-translatable spans are masked as `{v0}`, `{v1}`, etc. The `save_translated_section` MCP tool MUST deterministically validate that the exact set of `{vN}` placeholders in the translation matches the source chunk; if mismatched, reject the write with a structured diff so `agy` self-corrects.
3. **Coarse-Grained Batching**: Serve translation units by logical section (or ~1,500–3,000 source characters per batch), never single sentences. This minimizes tool round-trips, preserves academic context, and stays well within rate limits.
4. **Clean `stdout` / `stderr` Separation**:
   - In the MCP stdio server, **never** print logs to `stdout` (breaks JSON-RPC). Route all logging strictly to `stderr` or log files.
   - When invoking `agy --output-format stream-json`, parse NDJSON events from `stdout` and capture `stderr` for diagnostics.
5. **Graceful Resumption**: Every completed section is committed atomically to SQLite. If `agy` exits with a non-zero code or rate-limit error, `agy-translate --resume <job_id>` must resume cleanly from the next pending section without re-translating finished sections.

## 6. Testing & Verification

Before marking any feature or PR complete, run:

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

Test coverage expectations:
- **Unit tests** must cover: two-tier translatability detection (already-in-target-language skip, mixed-language paragraphs), `{vN}` placeholder extraction and mismatch rejection, SQLite job resumption, and NDJSON `stream-json` event parsing.
- **Integration tests** should use small synthetic/sample PDFs (single-column, two-column with inline math, and image-only scanned PDF) and mock the `agy` subprocess in CI so tests run offline without consuming live Antigravity quota.

## 7. Git Commit Convention & Workflow

Commit conventions are governed by this document (no mandatory local Git hooks). Both human contributors and AI coding agents must follow these rules.

### Format (Gitmoji)

```text
<gitmoji> (<scope>): <subject>

[optional body: explain "why" rather than "how"; English or Traditional Chinese allowed]

[optional footer: e.g., BREAKING CHANGE or Closes #12]
```

- **Subject line**: MUST be written in concise **English** (imperative mood, lowercase start, no trailing period).
- **Body & footer**: Optional; may freely mix **English and Traditional Chinese**.
- **Scope**: Optional when changes are repo-wide; otherwise use one of the module scopes: `mcp`, `pdf`, `translatability`, `storage`, `cli`, `web`, `skill`, `docs`, `ci`.

### Standard Gitmoji Types

| Gitmoji | Meaning | Example |
| :--- | :--- | :--- |
| `🎉` | Begin a project | `🎉 initialize agy-translate repository` |
| `✨` | Introduce new feature | `✨ (mcp): add inspect_pdf translatability tool` |
| `🐛` | Fix a bug | `🐛 (pdf): handle empty text layer on scanned pages` |
| `📝` | Add or update documentation | `📝 (docs): update MCP placeholder schema` |
| `♻️` | Refactor code (no behavior change) | `♻️ (storage): simplify SQLite section queries` |
| `✅` | Add, update, or pass tests | `✅ (translatability): add mixed-language unit tests` |
| `⚡️` | Improve performance | `⚡️ (pdf): cache font metrics during adaptive scaling` |
| `🔧` | Add or update configuration / dependencies | `🔧 add pyproject.toml and uv dependencies` |
| `🎨` | Improve code structure or formatting | `🎨 (cli): clean up Rich progress rendering` |
| `🔒️` | Fix security or ToS compliance issue | `🔒️ (cli): enforce scoped MCP permissions allowlist` |
| `🔥` | Remove code or files | `🔥 (web): remove unused prototype template` |
| `👷` | Add or update CI build system | `👷 (ci): add ruff and pytest workflow` |
| `🚀` | Deploy or release | `🚀 bump version to 0.1.0` |

### Branching & AI Agent Commit Discipline

- **Branching (Early Stage)**: Commit small, atomic changes directly to `main`. Keep unrelated refactors and features in separate commits.
- **Pre-Commit Verification**: Whenever code changes are included, run `uv run ruff check .`, `uv run ruff format --check .`, and `uv run pytest` before committing. Do not commit failing code.
- **No Attribution Trailers**: Do **not** append `Co-authored-by` or AI-generated attribution lines to commit messages.
- **Safety**: Never use `--no-verify` or `git push --force` without explicit user confirmation.
- **Optional Template**: A local commit template is provided in `.gitmessage` (enable locally with `git config commit.template .gitmessage`).

## 8. Related Documentation

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — Full architectural decisions, hybrid PDF pipeline, and state machine.
- [`docs/MCP_SPEC.md`](docs/MCP_SPEC.md) — Authoritative schemas for all 5 MCP tools.
- [`.gemini/skills/paper-translator/SKILL.md`](.gemini/skills/paper-translator/SKILL.md) — Behavioral specification for `agy` during translation runs.
