"""Batch folder PDF discovery and sequential quota-safe translation queue."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from agy_translate.agy_runner import AgyRunResult, StreamEvent, build_translation_prompt
from agy_translate.mcp_server.tools import TranslationService
from agy_translate.models import OutputMode
from agy_translate.sdk_runner import RunnerProtocol

BatchOutcome = Literal["completed", "skipped", "failed", "rate_limited", "pending"]


class BatchItemResult(BaseModel):
    """Result record for a single PDF in a batch folder translation run."""

    pdf_path: str
    job_id: str | None = None
    outcome: BatchOutcome
    reason: str | None = None


class BatchRunSummary(BaseModel):
    """Aggregated summary across all PDFs discovered in a batch folder."""

    total: int
    completed: int
    skipped: int
    failed: int
    items: list[BatchItemResult] = Field(default_factory=list)


def discover_batch_pdfs(folder: Path, *, recursive: bool = False) -> list[Path]:
    """Return sorted source PDFs in folder, excluding generated mono/bilingual outputs."""
    if not folder.is_dir():
        raise NotADirectoryError(f"Not a directory: {folder}")

    iterator = folder.rglob("*.pdf") if recursive else folder.glob("*.pdf")
    pdfs: list[Path] = []
    for path in iterator:
        if not path.is_file():
            continue
        lowered = path.name.lower()
        if lowered.endswith((".mono.pdf", ".bilingual.pdf")):
            continue
        pdfs.append(path.resolve())
    return sorted(pdfs)


def run_batch_folder(
    *,
    folder: Path,
    service: TranslationService,
    runner: RunnerProtocol,
    target_lang: str = "zh-TW",
    output_mode: OutputMode = "bilingual",
    output_dir: Path | None = None,
    recursive: bool = False,
    force_translate: bool = False,
    translate_references: bool = False,
    translate_tables: bool = True,
    translate_captions: bool = True,
    pages: str | None = None,
    continue_on_error: bool = False,
    model: str | None = None,
    effort: str | None = None,
    on_event: Callable[[Path, StreamEvent], None] | None = None,
) -> BatchRunSummary:
    """Pre-inspect and translate all PDFs in a folder sequentially, stopping on quota limits."""
    pdfs = discover_batch_pdfs(folder, recursive=recursive)
    items: list[BatchItemResult] = []
    halt_remaining = False

    for idx, pdf_path in enumerate(pdfs):
        if halt_remaining:
            items.append(
                BatchItemResult(
                    pdf_path=str(pdf_path),
                    outcome="pending",
                    reason="Halted earlier due to rate limit, quota exhaustion, or error.",
                )
            )
            continue

        insp = service.inspect_pdf(
            pdf_path=str(pdf_path),
            target_lang=target_lang,
            force_translate=force_translate,
            translate_references=translate_references,
            translate_tables=translate_tables,
            translate_captions=translate_captions,
            pages=pages,
            output_mode=output_mode,
        )
        if not insp.needs_translation:
            items.append(
                BatchItemResult(
                    pdf_path=str(pdf_path),
                    job_id=insp.job_id,
                    outcome="skipped",
                    reason=insp.skip_reason or "Target language threshold met.",
                )
            )
            continue

        per_file_output_dir = output_dir
        if per_file_output_dir is None:
            per_file_output_dir = pdf_path.parent / "translated"

        prompt = build_translation_prompt(
            pdf_path=pdf_path,
            target_lang=target_lang,
            output_mode=output_mode,
            output_dir=per_file_output_dir,
            force_translate=force_translate,
            translate_references=translate_references,
            translate_tables=translate_tables,
            translate_captions=translate_captions,
            pages=pages,
            job_id=insp.job_id,
        )

        def _forward(ev: StreamEvent, current_path: Path = pdf_path) -> None:
            if on_event is not None:
                on_event(current_path, ev)

        result: AgyRunResult = runner.run(
            prompt,
            on_event=_forward,
            model=model,
            effort=effort,
            cwd=Path.cwd(),
        )
        if result.status == "completed":
            items.append(
                BatchItemResult(
                    pdf_path=str(pdf_path),
                    job_id=insp.job_id,
                    outcome="completed",
                )
            )
        elif result.status in ("rate_limited", "quota_exhausted"):
            service.repo.update_job_status(
                insp.job_id,
                "RATE_LIMITED",
                error_message=result.error_message,
            )
            items.append(
                BatchItemResult(
                    pdf_path=str(pdf_path),
                    job_id=insp.job_id,
                    outcome="rate_limited",
                    reason=result.error_message,
                )
            )
            halt_remaining = True
        else:
            service.repo.update_job_status(
                insp.job_id,
                "FAILED",
                error_message=result.error_message,
            )
            items.append(
                BatchItemResult(
                    pdf_path=str(pdf_path),
                    job_id=insp.job_id,
                    outcome="failed",
                    reason=result.error_message,
                )
            )
            if not continue_on_error and idx < len(pdfs) - 1:
                halt_remaining = True

    completed = sum(1 for item in items if item.outcome == "completed")
    skipped = sum(1 for item in items if item.outcome == "skipped")
    failed = sum(1 for item in items if item.outcome in ("failed", "rate_limited"))
    return BatchRunSummary(
        total=len(pdfs),
        completed=completed,
        skipped=skipped,
        failed=failed,
        items=items,
    )
