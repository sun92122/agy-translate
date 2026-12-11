# Architecture Specification — agy-translate

## 1. Design Goals & Constraints

`agy-translate` translates academic PDF papers into a user-specified target language while preserving original visual layout (multi-column flow, figures, tables, inline/display math, and page alignment) and determining whether each document or region actually needs translation.

Key architectural constraints:
1. **Antigravity ToS Compliance**: All LLM reasoning and translation must run inside the **unmodified official `agy` runtime** via supported interfaces (`agy -p --output-format stream-json`, `agy acp`, MCP servers, and Skills). The outer application must never act as a raw model proxy or extract OAuth credentials.
2. **Layout Preservation First**: Default to in-place PDF reconstruction via **BabelDOC** Intermediate Representation (IR), with automatic OCR fallback for scanned/image-only PDFs.
3. **Dual Entry Points**: Support both a scriptable **CLI** and a **local Web UI** (drag-and-drop upload, live progress streaming, and side-by-side bilingual PDF preview).
4. **Resumability**: Persist all IR state, glossary entries, and translated sections locally so long papers (30+ pages) survive quota limits or interruptions.

---

## 2. High-Level System Architecture

`agy-translate` uses an **Antigravity-First (Control-Inversion)** architecture:

```text
+-------------------------------------------------------------------+
|  User Entry Points                                                |
|  [ CLI: agy-translate ]         [ Local Web UI: FastAPI + SPA ]   |
+-------------------------------+-----------------------------------+
                                |
                                | Spawns single high-level task:
                                | agy -p "<task>" --output-format stream-json
                                | (or agy acp for interactive sessions)
                                v
+-------------------------------------------------------------------+
|  Unmodified Official Antigravity Runtime (`agy`)                  |
|  - Loads `.gemini/skills/paper-translator/SKILL.md`               |
|  - Authenticates with Gemini via official cached credentials      |
|  - Executes agent loop: Inspect -> Glossary -> Translate -> Render|
+-------------------------------+-----------------------------------+
                                |
                                | MCP over stdio (5 deterministic tools)
                                v
+-------------------------------------------------------------------+
|  Local PDF Translation MCP Server (`agy-translate-mcp`)           |
|  +-----------------------+  +----------------------------------+  |
|  | Translatability Gate  |  | Hybrid PDF Engine                |  |
|  | - lingua-py lang ID   |  | - BabelDOC IR & Adaptive Layout  |  |
|  | - Formula/Code mask   |  | - PyMuPDF font & box inspection  |  |
|  | - Placeholder verify  |  | - Auto OCR fallback (scanned)    |  |
|  +-----------------------+  +----------------------------------+  |
|                               |                                   |
|                               v                                   |
|  +-------------------------------------------------------------+  |
|  | Local SQLite State & File Cache (~/.agy-translate/jobs/)    |  |
|  | - jobs, sections, glossary, translation_cache, IR artifacts |  |
|  +-------------------------------------------------------------+  |
+-------------------------------------------------------------------+
```

### Why Control Inversion?
- **ToS Safety**: `agy` owns the full agent loop and decides how to call tools, validate outputs, and retry formatting issues—fully complying with Section 6 of the Antigravity Terms of Service.
- **Superior Translation Quality**: Instead of isolated sentence translation, `agy` inspects the full paper outline and abstract first, builds a coherent domain glossary, and resolves ambiguous translatability edge cases using Gemini's reasoning.
- **Efficiency**: A 15-page paper requires a **single** `agy` session with ~6–10 coarse-grained MCP tool calls rather than hundreds of subprocess cold starts.

---

## 3. Hybrid PDF Processing Pipeline

### 3.1 Mode Selection (Native vs. Scanned)
During `inspect_pdf`, the engine analyzes character density and embedded image coverage per page using `PyMuPDF`:
- **Native Digital PDF (Default Path)**: Processed via **BabelDOC**'s decoupled IR pipeline—extracting exact character/line coordinates, font metadata, graphic blocks, and layout regions (`DocLayout-YOLO`), followed by in-place vector reconstruction.
- **Scanned / Image-Only PDF (OCR Fallback Path)**: When text-layer coverage falls below threshold (e.g., `< 10%` of pages contain selectable text), the job is flagged `is_scanned = true`. The engine activates BabelDOC's OCR workaround mode (`ocr_mode=auto` / white-box background overlay with OCR text recovery, or optional `MinerU` / `PaddleOCR` extraction) and warns the user in the UI/CLI that layout fidelity may be slightly reduced compared to native PDFs.

### 3.2 Two-Tier Translatability Gate
To fulfill "determine whether translation is needed," the system enforces a two-tier filter:

1. **Tier 1 — Document & Section Language Check**:
   - Samples body paragraphs per section with `lingua-py`.
   - Computes `target_lang_ratio` for both the full document and each section.
   - If the entire paper is already in `target_lang` (`>= 85%` threshold and `force=false`), `inspect_pdf` marks `needs_translation = false`, allowing `agy` to stop immediately and report why no translation was performed.
   - For mixed-language papers (e.g., English paper with a Chinese abstract), sections already in `target_lang` are automatically marked `SKIP_ALREADY_TARGET`.

2. **Tier 2 — Element & Inline Non-Translatable Masking**:
   - **Block-level skips**: Display equations (`Formula`), figures, page headers/footers, code blocks, and (configurable) author affiliations & `References` sections.
   - **Inline masking**: Inline mathematical variables, superscripts/subscripts (detected via math font patterns like `CMMI`/`CMSY` and baseline/font-size deltas), citation brackets, and URLs are replaced with opaque placeholders (`{v0}`, `{v1}`, ...).
   - **Agent semantic override**: For borderline elements (e.g., figure captions, table headers, domain acronyms), `agy` receives the element type metadata and applies the `SKILL.md` rules to keep untranslatable terms intact.

### 3.3 Paragraph Stitching & Glossary Consistency
- **Cross-Column / Cross-Page Stitching**: Before chunking, the IR engine merges hyphenated line breaks and logically continuous paragraphs split across two columns or page boundaries so Gemini translates complete grammatical units.
- **Two-Pass Terminology**: `agy` first reads the title, abstract, and section headings returned by `extract_ir_and_outline`, generates a normalized JSON glossary (e.g., `{"Attention": "注意力機制", "Transformer": "Transformer"}`), and stores it via the job state so every subsequent section batch uses consistent terminology.

### 3.4 Adaptive Typesetting & Font Subsetting
When `render_translated_pdf` writes translations back into the original IR bounding boxes:
1. Unmasks `{vN}` placeholders back to their original vector glyphs/coordinates.
2. Applies automatic CJK–Latin spacing where appropriate.
3. Measures wrapped text height against the original paragraph bounding box at scale `1.0`. If overflow occurs (common in ZH->EN or EN->DE/ES), iteratively decrements scale by `0.05` down to a readable floor (e.g., `0.70`) and adjusts line leading.
4. Embeds open-source target-language fonts (e.g., Noto Serif / Sans CJK matching original serif/sans-serif style) with **font subsetting** to keep output PDF size compact.
5. Generates either a **monolingual** translated PDF, a **side-by-side / alternating bilingual** PDF, or both.

---

## 4. State Persistence & Resumability

Job state is persisted in `~/.agy-translate/state.db` (SQLite) with artifact files in `~/.agy-translate/jobs/<job_id>/`:

| Table | Purpose |
| :--- | :--- |
| `jobs` | `job_id`, `source_pdf_path`, `source_sha256`, `target_lang`, `output_mode`, `is_scanned`, `status`, `created_at`, `updated_at` |
| `sections` | `job_id`, `section_id`, `title`, `detected_lang`, `status` (`PENDING`, `SKIPPED`, `TRANSLATED`, `FAILED`), `chunk_count` |
| `chunks` | `job_id`, `section_id`, `chunk_id`, `source_masked_text`, `placeholders_json`, `translated_text`, `content_hash` |
| `glossary` | `job_id`, `source_term`, `target_term`, `notes` |
| `translation_cache` | `cache_key` (`SHA-256(source + target_lang + glossary_hash)`), `translated_text` for instant cache hits on re-runs |

### Quota & Failure Recovery
`agy_runner.py` monitors the `agy --output-format stream-json` NDJSON stream (`init`, `step_update`, `result`) and `stderr`:
- If `agy` exits due to rate limiting (`429`), weekly quota exhaustion, or network interruption, all previously saved sections remain safely committed in SQLite.
- Running `agy-translate --resume <job_id>` (or clicking **Resume** in the Web UI) starts a fresh `agy` invocation that reads `get_job_status(job_id)` and continues strictly from the remaining `PENDING` sections.

---

## 5. Outer Interface Design (CLI & Local Web UI)

### 5.1 CLI (`src/agy_translate/cli.py`)
- Validates `agy` availability and local MCP registration.
- Spawns `agy -p "<structured prompt>" --output-format stream-json` (plus optional `--model` and `--effort`).
- Renders real-time Rich terminal progress bars by tracking `step_update` events and SQLite section completion counts.

### 5.2 Local Web UI (`src/agy_translate/web/`)
- **Backend**: `FastAPI` serving REST endpoints (`POST /api/jobs`, `GET /api/jobs/{id}`, `POST /api/jobs/{id}/resume`, `GET /api/jobs/{id}/pdf/{variant}`) and an **SSE** endpoint (`GET /api/jobs/{id}/events`) streaming live agent progress and section updates.
- **Frontend**: Lightweight local SPA supporting:
  - Drag-and-drop PDF upload + target language / output mode / reference-skip toggles.
  - Pre-flight translatability summary card (detected language, scanned PDF warning).
  - Live progress tracker (glossary preview + per-section status).
  - Synchronized dual-pane PDF viewer (Original vs. Translated) powered by `pdf.js`.

---

## 6. Security, Permissions & Future Scaling

- **Least-Privilege Permissions**: Users configure Antigravity's `permissions.allow` to whitelist only the 5 `agy-translate` MCP tools (`inspect_pdf`, `extract_ir_and_outline`, `get_section_chunks`, `save_translated_section`, `render_translated_pdf`). Shell execution and arbitrary file writes remain gated.
- **Enterprise / Multi-User Scaling Path**: Personal Antigravity subscriptions cannot be shared across users or deployed as a public SaaS backend. Because the PDF engine and MCP Server are completely decoupled from `agy`, migrating to a multi-user cloud deployment only requires replacing `agy_runner.py` with the official `antigravity-sdk-python` (`pip install google-antigravity`) authenticated via a Gemini API Key or Vertex AI ADC—zero changes to the PDF IR engine or MCP tools.
