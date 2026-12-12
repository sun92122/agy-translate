# agy-translate

English | [繁體中文](docs/README_zh.md)

**agy-translate** is a local, layout-preserving academic PDF translation studio powered by **Google Antigravity CLI (`agy`)** and Gemini models. It extracts text from research papers, automatically determines what needs to be translated, and produces monolingual and bilingual PDFs while keeping multi-column layouts, figures, tables, and mathematical formulas intact.

> **Recommended Workflow — Local Web UI**: Start `uv run agy-translate web` and work in your browser with drag-and-drop PDFs or arXiv imports, live `agy` MCP console & token telemetry, section chunk inspection, and a synchronized side-by-side PDF reader.

## Key Features

- **Local Web UI Studio (Primary Interface)**:
  - Single-column workspace with **Light & Dark themes** and automatic **browser language detection** (`English`, `繁體中文`, `简体中文`, `日本語`, `한국어`).
  - **Live `agy` Telemetry & Console**: Watch `agy` MCP tool calls, streaming responses, token usage breakdown, `stderr`, and downloadable `.jsonl` logs in real time, with cooperative cancellation and resumability.
  - **Lazy Continuous Dual-Pane PDF Preview**: Side-by-side Original vs. Translated vertical page stacks rendered cleanly on the server, with synchronized scrolling, synchronized zoom (`Fit Width` / custom %), **Theater Mode**, and dedicated download buttons (`both` separate Mono + Bilingual PDFs recommended by default).
  - **Section Chunk Inspector & Domain Glossary**: Inspect `{vN}`-masked source paragraphs beside their translations and search paper-wide terminology.
- **Layout-Preserving Hybrid Engine**: Preserves multi-column layouts, IEEE drop-caps & Roman headings, Elsevier spaced headings, vector figures, inline/display math, and page alignment—with automatic **OCR fallback** (`rapidocr-onnxruntime` / Tesseract) for scanned, image-only PDFs and optional BabelDOC support.
- **Smart Translatability Detection**: Automatically checks whether a paper or section is already in your target language (`>= 85%` threshold) to skip unnecessary translation, while protecting math formulas, code blocks, URLs, DOIs, citations (`{vN}` placeholders), and offering toggles for references, tables, captions, and page ranges.
- **Antigravity ToS-Compliant**: Runs entirely through the unmodified official `agy` CLI using a local MCP Server, `.agents/skills.json` / `.gemini/skills/paper-translator/SKILL.md`, and scoped `--settings` permissions (`mcp(agy-translate/<tool>)`)—never extracting OAuth tokens or using `agy` as a raw model proxy.
- **Consistent Terminology & Resumable Jobs**: Builds a paper-wide glossary before translating and persists section progress, telemetry, and translation cache locally in SQLite (`~/.agy-translate/state.db`).

## Getting Started

### Option A: Download Standalone Executable (GitHub Releases — Recommended for Non-Developers)

No Python or `uv` setup required. Download the standalone build for your OS from [**GitHub Releases**](https://github.com/sun92122/agy-translate/releases):

| Platform | Asset | How to Run |
| :--- | :--- | :--- |
| **macOS (Apple Silicon `arm64`)** | `agy-translate-macos-arm64.zip` | Unzip and double-click `agy-translate` |
| **Windows (`x64`)** | `agy-translate-windows-x64.exe` | Double-click `agy-translate-windows-x64.exe` |
| **Linux (`x64`)** | `agy-translate-linux-x64` | Run `chmod +x agy-translate-linux-x64 && ./agy-translate-linux-x64` |

When launched without arguments, the executable automatically starts the local Web UI on an open port (default `http://127.0.0.1:8765`), opens your browser, and displays the **Antigravity (`agy`) Setup Guide** in the browser so you can install/verify `agy` and register the local MCP server in one click.

> [!WARNING]
> **Unsigned Binary Security Notice**
> Release executables are not code-signed with paid Apple Developer or Microsoft Authenticode certificates:
> - **macOS Gatekeeper**: On first launch, macOS may say *"cannot be opened because the developer cannot be verified"*. **Right-click → Open** (click *Open* again if prompted), or run `xattr -dr com.apple.quarantine ./agy-translate` in Terminal.
> - **Windows SmartScreen**: On first launch, Windows Defender may show *"Windows protected your PC"*. Click **More info → Run anyway**.
> - **Checksums**: You can verify any download against `SHA256SUMS.txt` attached to each GitHub Release.

---

### Option B: Install & Run from Source (`uv`)

Prerequisites:
- **Python** 3.11+ (managed with [`uv`](https://docs.astral.sh/uv/))
- **Google Antigravity CLI (`agy`)** installed on `PATH` and signed in locally
- macOS, Linux, or Windows (WSL2)

#### 1. Install Google Antigravity CLI (`agy`)

Install the official **Google Antigravity CLI** ([antigravity.google](https://antigravity.google)):

- **macOS / Linux**:
  ```bash
  curl -fsSL https://antigravity.google/cli/install.sh | bash
  ```
  *(Optional on macOS via Homebrew)*:
  ```bash
  brew install --cask antigravity-cli
  ```

- **Windows (PowerShell)**:
  ```powershell
  irm https://antigravity.google/cli/install.ps1 | iex
  ```

- **Windows (CMD)**:
  ```cmd
  curl -fsSL https://antigravity.google/cli/install.cmd -o install.cmd && install.cmd && del install.cmd
  ```

Verify the installation and sign in on first launch:

```bash
agy --version
agy
```

#### 2. Install `agy-translate`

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

#### 3. Register the Local MCP Server

Register `agy-translate` with `agy` and view the scoped `permissions.allow` ruleset (you can also click **Register MCP** directly in the Web UI):

```bash
uv run agy-translate setup --register
```

This registers `agy-translate` via `agy mcp add` with scoped rules limited to the 5 local tools (`inspect_pdf`, `extract_ir_and_outline`, `get_section_chunks`, `save_translated_section`, `render_translated_pdf`). Never bypass permission scoping with unrestricted skip flags.

## Quick Start — Local Web UI (Recommended)

Launch the local Web UI server:

```bash
uv run agy-translate web --port 8765
# Or launch and open browser immediately:
uv run agy-translate web --port 8765 --open
```

When running in an interactive terminal, single-key shortcuts are available directly in the server console (use `--no-shortcuts` to disable):
- `o` — Open Web UI in your default browser
- `s` — Show running jobs and recent job status table
- `u` — Print Local / Network URLs
- `c` — Clear console and reprint banner
- `h` — Show shortcut help
- `q` — Gracefully stop the server (prompts `[y/N]` confirmation and warns if jobs are active)

Open **`http://127.0.0.1:8765`** in your browser:

1. **Check System Status**: Confirm `agy` and `MCP: Registered` badges are green in the top bar (click **Register MCP** if missing), and pick your preferred theme or UI language (`English`, `繁體中文`, `简体中文`, `日本語`, `한국어`).
2. **Add Paper(s)**: Drag and drop one or more local PDFs, or switch to **arXiv ID / URL**.
3. **Choose Output Settings**: Select target language (`zh-TW`, `zh-CN`, `ja`, `ko`, `en`, etc.) and output mode (**Separate Both PDFs (Recommended)** produces both Monolingual and Bilingual 2-Up PDFs; optional **Advanced Settings** let you override `Model`, `Reasoning Effort`, `Page Range`, or toggles).
4. **Run**: Click **Inspect Only** for a zero-quota pre-flight check, or **Translate** to start `agy` immediately.
5. **Monitor, Compare & Download**: Follow progress in **`agy` Live Console & Logs** and **Sections & Glossary**, read side-by-side in **PDF Preview & Comparison** (or **Theater Mode**), and click **Download Mono** or **Download Bilingual** when ready.

## CLI Workflows (Automation & Headless Use)

For scripted runs, batch directories, or Zotero libraries:

```bash
# Pre-flight inspection (local, zero quota used)
uv run agy-translate inspect path/to/paper.pdf --target-lang zh-TW

# Translate via `agy` CLI
uv run agy-translate translate path/to/paper.pdf --target-lang zh-TW --output-mode both
uv run agy-translate translate path/to/paper.pdf -t zh-TW -m both --pages 1-3 --no-translate-captions -o ./output

# Direct arXiv ID or URL
uv run agy-translate arxiv 1706.03762 --target-lang zh-TW --output-mode both

# Batch-translate a folder of PDFs (auto-skips target-lang PDFs & halts cleanly on quota limits)
uv run agy-translate batch ./papers --recursive --target-lang zh-TW --output-dir ./translated

# Local Zotero library query & translation
uv run agy-translate zotero list --collection "LLM-Papers"
uv run agy-translate zotero translate --key ATTKEY01 --target-lang zh-TW

# Check status or resume an interrupted job
uv run agy-translate status
uv run agy-translate --resume <job_id>
```

Optional Enterprise SDK backend (`uv sync --extra enterprise`):

```bash
uv run agy-translate translate path/to/paper.pdf --backend sdk
```

## Documentation

- [AGENTS.md](AGENTS.md) — Coding standards, Antigravity ToS guardrails, and verification workflow
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — System architecture, hybrid PDF pipeline, and state persistence
- [docs/MCP_SPEC.md](docs/MCP_SPEC.md) — Exact JSON schemas for the 5 local MCP tools
- [.gemini/skills/paper-translator/SKILL.md](.gemini/skills/paper-translator/SKILL.md) — Agent workflow instructions loaded by `agy`

## Repository & License

- **GitHub**: [https://github.com/sun92122/agy-translate](https://github.com/sun92122/agy-translate)
- **Antigravity Official Site**: [https://antigravity.google](https://antigravity.google)
- **License**: Released under the [MIT License](LICENSE).

> **Terms of Service Notice**: This tool is designed for personal local use with your own authenticated official Antigravity CLI (`agy`). Do not share personal Antigravity credentials or deploy personal subscriptions as a multi-user service.
