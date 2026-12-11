"""FastAPI backend, SSE progress streaming, and PDF serving for agy-translate Web UI."""

from __future__ import annotations

import asyncio
import json
import secrets
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from agy_translate import __version__
from agy_translate.agy_runner import (
    AgyRunner,
    StreamEvent,
    build_resume_prompt,
    build_translation_prompt,
)
from agy_translate.config import AppConfig
from agy_translate.mcp_server.tools import TranslationService
from agy_translate.models import JobDetailResponse, JobStatus, OutputMode
from agy_translate.sdk_runner import RunnerProtocol
from agy_translate.workflows.arxiv import download_arxiv_pdf, parse_arxiv_identifier

_TERMINAL_STATUSES: set[JobStatus] = {"COMPLETED", "SKIPPED", "FAILED", "RATE_LIMITED"}


class JobEventBus:
    """In-memory per-job pub/sub queue for SSE progress streaming."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[asyncio.Queue[dict[str, Any] | None]]] = {}
        self._active_tasks: dict[str, asyncio.Task[None]] = {}

    def is_running(self, job_id: str) -> bool:
        task = self._active_tasks.get(job_id)
        return task is not None and not task.done()

    def register_task(self, job_id: str, task: asyncio.Task[None]) -> None:
        self._active_tasks[job_id] = task

    def subscribe(self, job_id: str) -> asyncio.Queue[dict[str, Any] | None]:
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._subscribers.setdefault(job_id, []).append(queue)
        return queue

    def unsubscribe(self, job_id: str, queue: asyncio.Queue[dict[str, Any] | None]) -> None:
        subs = self._subscribers.get(job_id, [])
        if queue in subs:
            subs.remove(queue)

    async def publish(self, job_id: str, event_name: str, data: dict[str, Any]) -> None:
        for queue in list(self._subscribers.get(job_id, [])):
            await queue.put({"event": event_name, "data": data})

    async def close_stream(self, job_id: str) -> None:
        for queue in list(self._subscribers.get(job_id, [])):
            await queue.put(None)


def _format_sse(event_name: str, data: dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _new_job_id() -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    return f"job_{stamp}_{secrets.token_hex(3)}"


def create_app(
    config: AppConfig | None = None,
    runner_factory: Callable[[], RunnerProtocol] | None = None,
) -> FastAPI:
    """Create the local FastAPI application for agy-translate."""
    app_config = config or AppConfig()
    app_config.ensure_dirs()
    service = TranslationService(app_config)
    make_runner = runner_factory or AgyRunner
    bus = JobEventBus()

    app = FastAPI(title="agy-translate Web UI", version=__version__)
    static_dir = Path(__file__).parent / "static"
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
    batch_lock = asyncio.Lock()

    async def _run_job_background(job_id: str, prompt: str, *, use_lock: bool = False) -> None:
        async def _execute() -> None:
            runner = make_runner()
            if not runner.is_agy_available():
                msg = "Official `agy` CLI not found on PATH."
                service.repo.update_job_status(job_id, "FAILED", error_message=msg)
                await bus.publish(job_id, "error", {"job_id": job_id, "message": msg})
                await bus.close_stream(job_id)
                return

            ensure_fn = getattr(runner, "ensure_mcp_registered", None)
            if callable(ensure_fn):
                ensure_fn()

            service.repo.update_job_status(job_id, "IN_PROGRESS")
            initial_detail = service.repo.get_job_detail(job_id)
            if initial_detail is not None:
                await bus.publish(job_id, "progress", initial_detail.model_dump(mode="json"))

            async def _on_event(ev: StreamEvent) -> None:
                await bus.publish(
                    job_id,
                    "step_update",
                    {
                        "job_id": job_id,
                        "event_type": ev.event_type,
                        "step": ev.step,
                        "message": ev.message,
                    },
                )
                snapshot = service.repo.get_job_detail(job_id)
                if snapshot is not None:
                    await bus.publish(job_id, "progress", snapshot.model_dump(mode="json"))

            try:
                result = await runner.run_async(prompt, on_event=_on_event, cwd=Path.cwd())
            except Exception as exc:  # pragma: no cover - defensive guard
                service.repo.update_job_status(job_id, "FAILED", error_message=str(exc))
                await bus.publish(job_id, "error", {"job_id": job_id, "message": str(exc)})
                await bus.close_stream(job_id)
                return

            current = service.repo.get_job(job_id)
            if result.status == "completed":
                if current is not None and current.status not in ("COMPLETED", "SKIPPED"):
                    service.repo.update_job_status(job_id, "COMPLETED")
                final_detail = service.repo.get_job_detail(job_id)
                await bus.publish(
                    job_id,
                    "done",
                    final_detail.model_dump(mode="json") if final_detail else {"job_id": job_id},
                )
            else:
                mapped_status: JobStatus = (
                    "RATE_LIMITED"
                    if result.status in ("rate_limited", "quota_exhausted")
                    else "FAILED"
                )
                service.repo.update_job_status(
                    job_id,
                    mapped_status,
                    error_message=result.error_message,
                )
                await bus.publish(
                    job_id,
                    "error",
                    {
                        "job_id": job_id,
                        "status": mapped_status,
                        "message": result.error_message
                        or f"agy exited with status {result.status}",
                    },
                )
            await bus.close_stream(job_id)

        if use_lock:
            async with batch_lock:
                await _execute()
        else:
            await _execute()

    def _schedule_job(job_id: str, prompt: str, *, use_lock: bool = False) -> None:
        if bus.is_running(job_id):
            return
        task = asyncio.create_task(_run_job_background(job_id, prompt, use_lock=use_lock))
        bus.register_task(job_id, task)

    @app.get("/", response_class=HTMLResponse)
    async def index() -> FileResponse:
        return FileResponse(static_dir / "index.html")

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        runner = make_runner()
        return {
            "status": "ok",
            "agy_available": runner.is_agy_available(),
            "version": __version__,
        }

    @app.get("/api/jobs")
    async def list_jobs() -> list[JobDetailResponse]:
        jobs = service.repo.list_jobs(limit=30)
        details: list[JobDetailResponse] = []
        for job in jobs:
            detail = service.repo.get_job_detail(job.job_id)
            if detail is not None:
                details.append(detail)
        return details

    @app.post("/api/jobs")
    async def create_job(
        file: Annotated[UploadFile, File()],
        target_lang: Annotated[str, Form()] = "zh-TW",
        output_mode: Annotated[OutputMode, Form()] = "bilingual",
        force_translate: Annotated[bool, Form()] = False,
        translate_references: Annotated[bool, Form()] = False,
        translate_tables: Annotated[bool, Form()] = True,
        translate_captions: Annotated[bool, Form()] = True,
        pages: Annotated[str | None, Form()] = None,
        auto_start: Annotated[bool, Form()] = True,
    ) -> dict[str, Any]:
        raw_name = Path(file.filename or "paper.pdf").name
        if not raw_name.lower().endswith(".pdf"):
            raise HTTPException(status_code=400, detail="Only PDF files are supported.")

        job_id = _new_job_id()
        job_dir = app_config.job_dir(job_id)
        job_dir.mkdir(parents=True, exist_ok=True)
        dest_pdf = job_dir / raw_name
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="Uploaded PDF file is empty.")
        dest_pdf.write_bytes(content)

        clean_pages = pages.strip() if pages and pages.strip() else None
        try:
            inspect_res = service.inspect_pdf(
                pdf_path=str(dest_pdf),
                target_lang=target_lang,
                force_translate=force_translate,
                translate_references=translate_references,
                translate_tables=translate_tables,
                translate_captions=translate_captions,
                pages=clean_pages,
                output_mode=output_mode,
                job_id=job_id,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid PDF: {exc}") from exc

        started = False
        if auto_start and inspect_res.needs_translation:
            prompt = build_translation_prompt(
                pdf_path=dest_pdf,
                target_lang=target_lang,
                output_mode=output_mode,
                output_dir=job_dir / "output",
                force_translate=force_translate,
                translate_references=translate_references,
                translate_tables=translate_tables,
                translate_captions=translate_captions,
                pages=clean_pages,
                job_id=job_id,
            )
            _schedule_job(job_id, prompt)
            started = True

        detail = service.repo.get_job_detail(job_id)
        return {
            "inspection": inspect_res.model_dump(mode="json"),
            "started": started,
            "detail": detail.model_dump(mode="json") if detail else None,
        }

    @app.post("/api/jobs/arxiv")
    async def create_arxiv_job(
        arxiv_id: Annotated[str, Form()],
        target_lang: Annotated[str, Form()] = "zh-TW",
        output_mode: Annotated[OutputMode, Form()] = "bilingual",
        force_translate: Annotated[bool, Form()] = False,
        translate_references: Annotated[bool, Form()] = False,
        translate_tables: Annotated[bool, Form()] = True,
        translate_captions: Annotated[bool, Form()] = True,
        pages: Annotated[str | None, Form()] = None,
        auto_start: Annotated[bool, Form()] = True,
    ) -> dict[str, Any]:
        parsed_id = parse_arxiv_identifier(arxiv_id)
        if parsed_id is None:
            raise HTTPException(status_code=400, detail=f"Invalid arXiv ID or URL: {arxiv_id}")

        job_id = _new_job_id()
        job_dir = app_config.job_dir(job_id)
        job_dir.mkdir(parents=True, exist_ok=True)
        try:
            dest_pdf = await asyncio.to_thread(download_arxiv_pdf, parsed_id, job_dir)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"arXiv download failed: {exc}") from exc

        clean_pages = pages.strip() if pages and pages.strip() else None
        inspect_res = service.inspect_pdf(
            pdf_path=str(dest_pdf),
            target_lang=target_lang,
            force_translate=force_translate,
            translate_references=translate_references,
            translate_tables=translate_tables,
            translate_captions=translate_captions,
            pages=clean_pages,
            output_mode=output_mode,
            job_id=job_id,
        )
        started = False
        if auto_start and inspect_res.needs_translation:
            prompt = build_translation_prompt(
                pdf_path=dest_pdf,
                target_lang=target_lang,
                output_mode=output_mode,
                output_dir=job_dir / "output",
                force_translate=force_translate,
                translate_references=translate_references,
                translate_tables=translate_tables,
                translate_captions=translate_captions,
                pages=clean_pages,
                job_id=job_id,
            )
            _schedule_job(job_id, prompt)
            started = True

        detail = service.repo.get_job_detail(job_id)
        return {
            "inspection": inspect_res.model_dump(mode="json"),
            "started": started,
            "detail": detail.model_dump(mode="json") if detail else None,
        }

    @app.post("/api/jobs/batch")
    async def create_batch_jobs(
        files: Annotated[list[UploadFile], File()],
        target_lang: Annotated[str, Form()] = "zh-TW",
        output_mode: Annotated[OutputMode, Form()] = "bilingual",
        force_translate: Annotated[bool, Form()] = False,
        translate_references: Annotated[bool, Form()] = False,
        translate_tables: Annotated[bool, Form()] = True,
        translate_captions: Annotated[bool, Form()] = True,
        pages: Annotated[str | None, Form()] = None,
        auto_start: Annotated[bool, Form()] = True,
    ) -> dict[str, Any]:
        if not files:
            raise HTTPException(status_code=400, detail="No PDF files uploaded.")

        clean_pages = pages.strip() if pages and pages.strip() else None
        created: list[dict[str, Any]] = []
        for file in files:
            raw_name = Path(file.filename or "paper.pdf").name
            if not raw_name.lower().endswith(".pdf"):
                continue
            content = await file.read()
            if not content:
                continue
            job_id = _new_job_id()
            job_dir = app_config.job_dir(job_id)
            job_dir.mkdir(parents=True, exist_ok=True)
            dest_pdf = job_dir / raw_name
            dest_pdf.write_bytes(content)

            inspect_res = service.inspect_pdf(
                pdf_path=str(dest_pdf),
                target_lang=target_lang,
                force_translate=force_translate,
                translate_references=translate_references,
                translate_tables=translate_tables,
                translate_captions=translate_captions,
                pages=clean_pages,
                output_mode=output_mode,
                job_id=job_id,
            )
            started = False
            if auto_start and inspect_res.needs_translation:
                prompt = build_translation_prompt(
                    pdf_path=dest_pdf,
                    target_lang=target_lang,
                    output_mode=output_mode,
                    output_dir=job_dir / "output",
                    force_translate=force_translate,
                    translate_references=translate_references,
                    translate_tables=translate_tables,
                    translate_captions=translate_captions,
                    pages=clean_pages,
                    job_id=job_id,
                )
                _schedule_job(job_id, prompt, use_lock=True)
                started = True
            detail = service.repo.get_job_detail(job_id)
            created.append(
                {
                    "inspection": inspect_res.model_dump(mode="json"),
                    "started": started,
                    "detail": detail.model_dump(mode="json") if detail else None,
                }
            )
        return {"jobs": created}

    @app.get("/api/jobs/{job_id}")
    async def get_job(job_id: str) -> JobDetailResponse:
        detail = service.repo.get_job_detail(job_id)
        if detail is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
        return detail

    @app.post("/api/jobs/{job_id}/resume")
    async def resume_job(job_id: str) -> dict[str, Any]:
        detail = service.repo.get_job_detail(job_id)
        if detail is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
        if detail.job.status == "COMPLETED":
            return {"status": "already_completed", "job_id": job_id}

        job_dir = app_config.job_dir(job_id)
        if detail.sections:
            prompt = build_resume_prompt(
                job_id=job_id,
                output_mode=detail.job.output_mode,
                output_dir=job_dir / "output",
            )
        else:
            prompt = build_translation_prompt(
                pdf_path=Path(detail.job.source_pdf_path),
                target_lang=detail.job.target_lang,
                output_mode=detail.job.output_mode,
                output_dir=job_dir / "output",
                force_translate=detail.job.force_translate,
                translate_references=detail.job.translate_references,
                translate_tables=detail.job.translate_tables,
                translate_captions=detail.job.translate_captions,
                pages=detail.job.pages,
                job_id=job_id,
            )
        _schedule_job(job_id, prompt)
        return {"status": "started", "job_id": job_id}

    @app.get("/api/jobs/{job_id}/events")
    async def stream_events(job_id: str) -> StreamingResponse:
        detail = service.repo.get_job_detail(job_id)
        if detail is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")

        async def _event_generator() -> AsyncIterator[str]:
            snapshot = service.repo.get_job_detail(job_id)
            if snapshot is None:
                return
            yield _format_sse("progress", snapshot.model_dump(mode="json"))

            if snapshot.job.status in _TERMINAL_STATUSES and not bus.is_running(job_id):
                terminal_event = (
                    "error" if snapshot.job.status in ("FAILED", "RATE_LIMITED") else "done"
                )
                yield _format_sse(terminal_event, snapshot.model_dump(mode="json"))
                return

            queue = bus.subscribe(job_id)
            try:
                while True:
                    msg = await queue.get()
                    if msg is None:
                        break
                    yield _format_sse(msg["event"], msg["data"])
                    if msg["event"] in ("done", "error"):
                        break
            finally:
                bus.unsubscribe(job_id, queue)

        return StreamingResponse(_event_generator(), media_type="text/event-stream")

    @app.get("/api/jobs/{job_id}/pdf/{variant}")
    async def get_pdf(job_id: str, variant: str) -> FileResponse:
        job = service.repo.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")

        if variant == "original":
            target_path = Path(job.source_pdf_path)
        elif variant == "mono":
            mono_str = job.outputs.get("mono_pdf")
            if not mono_str:
                raise HTTPException(status_code=404, detail="Monolingual PDF not generated yet.")
            target_path = Path(mono_str)
        elif variant == "bilingual":
            bi_str = job.outputs.get("bilingual_pdf")
            if not bi_str:
                raise HTTPException(status_code=404, detail="Bilingual PDF not generated yet.")
            target_path = Path(bi_str)
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported PDF variant: {variant}")

        if not target_path.is_file():
            raise HTTPException(
                status_code=404, detail=f"PDF file missing on disk: {target_path.name}"
            )
        return FileResponse(target_path, media_type="application/pdf", filename=target_path.name)

    return app
