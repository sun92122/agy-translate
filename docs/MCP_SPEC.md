# MCP Server Tool Specification (`agy-translate-mcp`)

The local `agy-translate` MCP Server runs over `stdio` using `MCPServer` (`mcp.server.mcpserver`, the `mcp` v2 successor to `FastMCP`). It exposes **5 deterministic tools** so the unmodified `agy` runtime can inspect, translate, validate, and render PDF documents without receiving raw PDF binary or coordinate bloat in its context window.

All tools return structured JSON objects and follow strict `stdout` hygiene (all logs and library `stdout` output are redirected to `stderr`).

---

## 1. `inspect_pdf`

Performs fast pre-flight analysis on a local PDF to determine document structure, scanned status, and **whether translation is needed**.

### Input Schema
```json
{
  "pdf_path": "/abs/path/to/paper.pdf",
  "target_lang": "zh-TW",
  "force_translate": false,
  "translate_references": false,
  "translate_tables": true,
  "translate_captions": true,
  "pages": null
}
```

### Output Schema
```json
{
  "job_id": "job_20261211_a1b2c3",
  "page_count": 14,
  "is_scanned": false,
  "recommended_engine": "babeldoc_native",
  "detected_primary_lang": "en",
  "target_lang_ratio": 0.02,
  "needs_translation": true,
  "skip_reason": null,
  "warnings": []
}
```

### Behavior Notes
- If `target_lang_ratio >= 0.85` and `force_translate == false`, sets `needs_translation: false` and `skip_reason: "Document is already predominantly in target language (zh-TW)."`
- If `is_scanned == true`, sets `recommended_engine: "babeldoc_ocr_fallback"` and appends a warning noting OCR mode will be used.

---

## 2. `extract_ir_and_outline`

Runs layout analysis (BabelDOC / DocLayout-YOLO, plus OCR if scanned), builds and persists the Intermediate Representation (IR), masks non-translatable elements into `{vN}` placeholders, and returns a compact outline for glossary creation.

### Input Schema
```json
{
  "job_id": "job_20261211_a1b2c3"
}
```

### Output Schema
```json
{
  "job_id": "job_20261211_a1b2c3",
  "title": "Attention Is All You Need",
  "abstract_sample": "The dominant sequence transduction models are based on...",
  "sections": [
    {
      "section_id": "sec_00",
      "title": "Abstract & Introduction",
      "detected_lang": "en",
      "status": "PENDING",
      "chunk_count": 6,
      "estimated_chars": 2450
    },
    {
      "section_id": "sec_06",
      "title": "References",
      "detected_lang": "en",
      "status": "SKIPPED",
      "skip_reason": "references_excluded",
      "chunk_count": 0,
      "estimated_chars": 0
    }
  ]
}
```

---

## 3. `get_section_chunks`

Fetches all translatable, placeholder-masked chunks for a specific section (plus any previously saved glossary terms for the job).

### Input Schema
```json
{
  "job_id": "job_20261211_a1b2c3",
  "section_id": "sec_00"
}
```

### Output Schema
```json
{
  "job_id": "job_20261211_a1b2c3",
  "section_id": "sec_00",
  "glossary": {
    "Self-Attention": "自注意力機制",
    "Transformer": "Transformer"
  },
  "chunks": [
    {
      "chunk_id": "chk_0001",
      "block_type": "heading",
      "source_text": "1 Introduction",
      "placeholders": []
    },
    {
      "chunk_id": "chk_0002",
      "block_type": "paragraph",
      "source_text": "We propose a new architecture with complexity {v0} per layer {v1}.",
      "placeholders": ["{v0}", "{v1}"]
    }
  ]
}
```

### Behavior Notes
- Automatically skips chunks that already have a valid hit in `translation_cache` (or marks them pre-filled) so `agy` only translates uncached content.

---

## 4. `save_translated_section`

Validates and atomically persists translations for a section (and optionally updates the job glossary).

### Input Schema
```json
{
  "job_id": "job_20261211_a1b2c3",
  "section_id": "sec_00",
  "glossary_updates": {
    "Multi-Head Attention": "多頭注意力機制"
  },
  "translations": [
    {
      "chunk_id": "chk_0001",
      "action": "translate",
      "translated_text": "1 緒論"
    },
    {
      "chunk_id": "chk_0002",
      "action": "translate",
      "translated_text": "我們提出了一種新架構，每層的複雜度為 {v0} {v1}。"
    }
  ]
}
```

### Validation Rules
- Every `chunk_id` in the section must be accounted for (`action: "translate"` or `action: "keep_original"` for agent-decided skips).
- For every `action: "translate"` item, the multiset of `{vN}` tokens in `translated_text` MUST exactly match `placeholders` from `get_section_chunks`.
- On mismatch, returns `"status": "validation_error"` with exact missing/extra placeholder diagnostics per `chunk_id` and writes nothing, prompting `agy` to fix and retry.

### Output Schema (Success)
```json
{
  "status": "saved",
  "section_id": "sec_00",
  "remaining_pending_sections": ["sec_01", "sec_02", "sec_03"]
}
```

---

## 5. `render_translated_pdf`

Reconstructs the translated PDF from the persisted IR and saved translations using BabelDOC's adaptive typesetting and font subsetting.

### Input Schema
```json
{
  "job_id": "job_20261211_a1b2c3",
  "output_mode": "bilingual",
  "output_dir": "/abs/path/to/output"
}
```
- `output_mode`: `"mono"` (translated only), `"bilingual"` (side-by-side or alternating pages), or `"both"`.

### Output Schema
```json
{
  "status": "completed",
  "job_id": "job_20261211_a1b2c3",
  "outputs": {
    "bilingual_pdf": "/abs/path/to/output/paper.zh-TW.bilingual.pdf"
  },
  "stats": {
    "total_sections": 7,
    "translated_sections": 5,
    "skipped_sections": 2,
    "overflow_scaled_paragraphs": 4,
    "engine_used": "babeldoc_native"
  }
}
```
