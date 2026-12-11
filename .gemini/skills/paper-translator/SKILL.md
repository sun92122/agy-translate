---
name: paper-translator
description: Layout-preserving academic PDF translation workflow using the local agy-translate MCP server. Evaluates translatability, builds a consistent domain glossary, translates sections while strictly preserving math/code placeholders, and renders mono or bilingual PDFs.
---

# Paper Translator Workflow (`agy-translate`)

Follow this deterministic workflow whenever asked to translate an academic PDF using `agy-translate`. Do not attempt to parse or edit PDF files directly with shell scripts—always use the `agy-translate` MCP tools.

## Step 1: Pre-Flight Inspection & Translatability Check

1. Call `inspect_pdf(pdf_path, target_lang, ...)` with the user's requested target language and options.
2. Check `needs_translation`:
   - If `needs_translation` is `false` (e.g., the paper is already in `target_lang`), **stop immediately** and report `skip_reason` to the user unless they explicitly requested `force_translate: true`.
   - If `is_scanned` is `true`, note the OCR fallback warning for your final summary.

## Step 2: Extract IR & Establish Domain Glossary

1. Call `extract_ir_and_outline(job_id)`.
2. Read the `title`, `abstract_sample`, and `sections` list.
3. Internally identify 10–25 key domain-specific technical terms, model names, and abbreviations, deciding which should be translated consistently (e.g., `Attention -> 注意力機制`) and which should remain in English (e.g., `Transformer`, `BERT`, `LoRA`, `BLEU`). You will pass these in `glossary_updates` on the first `save_translated_section` call.

## Step 3: Section-by-Section Translation Loop

For each section whose `status` is `PENDING` (skipping any `SKIPPED` or already `TRANSLATED` sections when resuming):

1. Call `get_section_chunks(job_id, section_id)`.
2. Translate every chunk in the section into `target_lang` following these **strict academic translation rules**:
   - **Preserve all `{vN}` placeholders verbatim**: Never delete, rename, duplicate, or alter `{v0}`, `{v1}`, etc. Keep natural spacing around placeholders.
   - **Smart semantic skip (`action: "keep_original"`)**: If an individual chunk is purely an author list, affiliation, equation label, code snippet, dataset identifier, or already written in `target_lang`, set `action: "keep_original"` instead of forcing a translation.
   - **Academic register & terminology**: Use formal academic phrasing in `target_lang` and strictly follow the established `glossary`.
   - **Layout awareness**: Keep headings and table cells concise to minimize text expansion and avoid excessive font scaling during PDF reconstruction.
3. Call `save_translated_section(job_id, section_id, translations, glossary_updates)`.
   - If the tool returns `"status": "validation_error"` (e.g., missing or malformed `{vN}` placeholders), inspect the error details, fix only the affected chunks, and call `save_translated_section` again until `"status": "saved"`.

## Step 4: Render Output PDF & Report

1. Once `remaining_pending_sections` is empty, call `render_translated_pdf(job_id, output_mode, output_dir)`.
2. Present a concise final report to the user containing:
   - Output PDF file path(s).
   - Summary stats (translated vs. skipped sections, engine used, and any OCR or overflow-scaling notes).
   - Key glossary terms used (if helpful).
