"""FastAPI backend, SSE progress streaming, and PDF serving for agy-translate Web UI."""

from __future__ import annotations

import asyncio
import inspect
import json
import secrets
import shutil
import sys
import time
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import pymupdf
from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from agy_translate import __version__
from agy_translate.agy_runner import (
    AgyQuotaGroup,
    AgyRunner,
    AgyRuntimeInfo,
    StreamEvent,
    build_resume_prompt,
    build_translation_prompt,
    is_frozen_executable,
    resolve_bundled_path,
)
from agy_translate.config import AppConfig
from agy_translate.mcp_server.tools import TranslationService
from agy_translate.models import (
    JobDetailResponse,
    JobRecord,
    JobStatus,
    JobTelemetry,
    OutputMode,
)
from agy_translate.sdk_runner import RunnerProtocol
from agy_translate.workflows.arxiv import download_arxiv_pdf, parse_arxiv_identifier

_TERMINAL_STATUSES: set[JobStatus] = {
    "COMPLETED",
    "SKIPPED",
    "FAILED",
    "RATE_LIMITED",
    "CANCELLED",
}


class JobEventBus:
    """In-memory per-job pub/sub queue, cancellation registry, and SSE helpers."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[asyncio.Queue[dict[str, Any] | None]]] = {}
        self._active_tasks: dict[str, asyncio.Task[None]] = {}
        self._cancel_events: dict[str, asyncio.Event] = {}

    def is_running(self, job_id: str) -> bool:
        task = self._active_tasks.get(job_id)
        return task is not None and not task.done()

    def active_jobs(self) -> int:
        return sum(1 for task in self._active_tasks.values() if not task.done())

    def register_task(
        self,
        job_id: str,
        task: asyncio.Task[None],
        cancel_event: asyncio.Event | None = None,
    ) -> None:
        self._active_tasks[job_id] = task
        if cancel_event is not None:
            self._cancel_events[job_id] = cancel_event

    def request_cancel(self, job_id: str) -> bool:
        if not self.is_running(job_id):
            return False
        ev = self._cancel_events.get(job_id)
        if ev is None:
            return False
        ev.set()
        return True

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
        self._cancel_events.pop(job_id, None)


def _format_sse(event_name: str, data: dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _new_job_id() -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    return f"job_{stamp}_{secrets.token_hex(3)}"


def _events_log_path(config: AppConfig, job_id: str) -> Path:
    return config.job_dir(job_id) / "agy_events.jsonl"


def _append_log_entry(log_path: Path, entry: dict[str, Any]) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _read_log_entries(log_path: Path) -> list[dict[str, Any]]:
    if not log_path.is_file():
        return []
    entries: list[dict[str, Any]] = []
    with log_path.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                entries.append(parsed)
    return entries


def _preview_tool_payload(ev: StreamEvent) -> tuple[Any | None, str | None]:
    su = ev.raw.get("step_update") if isinstance(ev.raw.get("step_update"), dict) else None
    if not su:
        return None, None
    tool_info = su.get("tool_info") if isinstance(su.get("tool_info"), dict) else None
    if not tool_info:
        return None, None
    params = tool_info.get("parameters")
    args_preview: Any | None = None
    if isinstance(params, dict):
        args_preview = params.get("Arguments") if "Arguments" in params else params
    output_val = tool_info.get("output")
    output_preview: str | None = None
    if output_val is not None:
        raw_str = str(output_val)
        output_preview = raw_str[:2000] + ("...(truncated)" if len(raw_str) > 2000 else "")
    return args_preview, output_preview


def _stage_from_tool(tool_name: str | None) -> str | None:
    if not tool_name:
        return None
    short = tool_name.split("/")[-1]
    if short == "inspect_pdf":
        return "inspect"
    if short == "extract_ir_and_outline":
        return "extract"
    if short in {"get_section_chunks", "save_translated_section"}:
        return "translate"
    if short == "render_translated_pdf":
        return "render"
    return None


def _active_section_from_event(ev: StreamEvent) -> str | None:
    su = ev.raw.get("step_update") if isinstance(ev.raw.get("step_update"), dict) else None
    if not su:
        return None
    tool_info = su.get("tool_info") if isinstance(su.get("tool_info"), dict) else None
    if not tool_info:
        return None
    params = tool_info.get("parameters") if isinstance(tool_info.get("parameters"), dict) else None
    if not params:
        return None
    args = params.get("Arguments") if isinstance(params.get("Arguments"), dict) else params
    sec_id = args.get("section_id")
    return str(sec_id) if sec_id is not None else None


def _clean_opt_str(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _resolve_static_dir() -> Path:
    bundled = resolve_bundled_path("agy_translate/web/static")
    if bundled is not None and bundled.is_dir():
        return bundled
    return Path(__file__).parent / "static"


def _detect_platform() -> str:
    if sys.platform == "darwin":
        return "macos"
    if sys.platform == "win32":
        return "windows"
    return "linux"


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
    app.state.event_bus = bus
    app.state.translation_service = service
    static_dir = _resolve_static_dir()
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
    batch_lock = asyncio.Lock()
    agy_info_lock = asyncio.Lock()
    agy_info_cache: dict[str, Any] = {"expires_at": 0.0, "payload": None}

    async def _run_job_background(
        job_id: str,
        prompt: str,
        *,
        cancel_event: asyncio.Event,
        model: str | None = None,
        effort: str | None = None,
        use_lock: bool = False,
    ) -> None:
        async def _execute() -> None:
            log_path = _events_log_path(app_config, job_id)
            runner = make_runner()
            started_mono = time.monotonic()
            existing_job = service.repo.get_job(job_id)
            telemetry = (
                existing_job.telemetry.model_copy(deep=True)
                if existing_job is not None
                else JobTelemetry()
            )
            if model is not None:
                telemetry.model = model
            if effort is not None:
                telemetry.effort = effort
            telemetry.current_stage = "inspect"
            service.repo.update_job_telemetry(job_id, telemetry)

            async def _record_log(entry: dict[str, Any]) -> None:
                _append_log_entry(log_path, entry)
                await bus.publish(job_id, "agy_log", {"job_id": job_id, "entry": entry})

            if not runner.is_agy_available():
                msg = "Official `agy` CLI not found on PATH."
                service.repo.update_job_status(job_id, "FAILED", error_message=msg)
                await _record_log(
                    {
                        "id": f"err_{secrets.token_hex(4)}",
                        "timestamp": datetime.now(UTC).isoformat(),
                        "category": "error",
                        "event_type": "error",
                        "step_index": None,
                        "state": "FAILED",
                        "tool_name": None,
                        "summary": msg,
                        "duration_seconds": None,
                        "usage": None,
                        "message": msg,
                        "args_preview": None,
                        "output_preview": None,
                        "is_error": True,
                    }
                )
                await bus.publish(job_id, "error", {"job_id": job_id, "message": msg})
                await bus.close_stream(job_id)
                return

            ensure_fn = getattr(runner, "ensure_mcp_registered", None)
            if callable(ensure_fn):
                await asyncio.to_thread(ensure_fn)

            service.repo.update_job_status(job_id, "IN_PROGRESS")
            await _record_log(
                {
                    "id": f"sys_{secrets.token_hex(4)}",
                    "timestamp": datetime.now(UTC).isoformat(),
                    "category": "system",
                    "event_type": "system",
                    "step_index": None,
                    "state": "STARTED",
                    "tool_name": None,
                    "summary": (
                        f"Started agy run (model={telemetry.model or 'default'}, "
                        f"effort={telemetry.effort or 'default'})"
                    ),
                    "duration_seconds": None,
                    "usage": None,
                    "message": None,
                    "args_preview": None,
                    "output_preview": None,
                    "is_error": False,
                }
            )
            initial_detail = service.repo.get_job_detail(job_id)
            if initial_detail is not None:
                await bus.publish(job_id, "progress", initial_detail.model_dump(mode="json"))

            agent_buffer: list[str] = []
            agent_step_index: int | None = None
            seen_tool_steps: set[int] = set()

            async def _flush_agent_buffer(
                *,
                usage: dict[str, int] | None = None,
                duration: float | None = None,
            ) -> None:
                nonlocal agent_step_index
                if not agent_buffer:
                    return
                text = "".join(agent_buffer).strip()
                step_idx = agent_step_index
                agent_buffer.clear()
                agent_step_index = None
                if not text:
                    return
                await _record_log(
                    {
                        "id": f"agent_{secrets.token_hex(4)}",
                        "timestamp": datetime.now(UTC).isoformat(),
                        "category": "agent",
                        "event_type": "agent_response",
                        "step_index": step_idx,
                        "state": "DONE",
                        "tool_name": None,
                        "summary": f"Agent response ({len(text)} chars)",
                        "duration_seconds": duration,
                        "usage": usage,
                        "message": text,
                        "args_preview": None,
                        "output_preview": None,
                        "is_error": False,
                    }
                )

            def _accumulate_usage(step_usage: dict[str, int], *, replace: bool) -> None:
                if replace:
                    telemetry.input_tokens = step_usage.get("input_tokens", telemetry.input_tokens)
                    telemetry.output_tokens = step_usage.get(
                        "output_tokens", telemetry.output_tokens
                    )
                    telemetry.thinking_tokens = step_usage.get(
                        "thinking_tokens", telemetry.thinking_tokens
                    )
                    telemetry.cache_read_tokens = step_usage.get(
                        "cache_read_tokens", telemetry.cache_read_tokens
                    )
                    telemetry.total_tokens = step_usage.get("total_tokens", telemetry.total_tokens)
                else:
                    telemetry.input_tokens += step_usage.get("input_tokens", 0)
                    telemetry.output_tokens += step_usage.get("output_tokens", 0)
                    telemetry.thinking_tokens += step_usage.get("thinking_tokens", 0)
                    telemetry.cache_read_tokens += step_usage.get("cache_read_tokens", 0)
                    telemetry.total_tokens += step_usage.get("total_tokens", 0)

            async def _on_event(ev: StreamEvent) -> None:
                nonlocal agent_step_index
                telemetry_dirty = False

                if ev.conversation_id and telemetry.conversation_id != ev.conversation_id:
                    telemetry.conversation_id = ev.conversation_id
                    telemetry_dirty = True

                is_agent_delta = (
                    ev.event_type == "step_update"
                    and ev.step_type == "agent_response"
                    and not ev.tool_name
                )

                if is_agent_delta:
                    if ev.message:
                        agent_buffer.append(ev.message)
                        agent_step_index = ev.step_index
                        await bus.publish(
                            job_id,
                            "agent_delta",
                            {
                                "job_id": job_id,
                                "step_index": ev.step_index,
                                "delta": ev.message,
                                "state": ev.state,
                            },
                        )
                    if str(ev.state or "").upper() == "DONE":
                        if ev.usage:
                            _accumulate_usage(ev.usage, replace=False)
                            telemetry_dirty = True
                        await _flush_agent_buffer(usage=ev.usage, duration=ev.duration_seconds)
                else:
                    await _flush_agent_buffer()

                    if ev.tool_name:
                        stage = _stage_from_tool(ev.tool_name)
                        if stage and telemetry.current_stage != stage:
                            telemetry.current_stage = stage
                            telemetry_dirty = True
                        sec_id = _active_section_from_event(ev)
                        if sec_id:
                            telemetry.active_section_id = sec_id
                            telemetry_dirty = True
                        step_key = ev.step_index if ev.step_index is not None else -1
                        if step_key >= 0:
                            if step_key not in seen_tool_steps:
                                seen_tool_steps.add(step_key)
                                telemetry.tool_calls_count += 1
                                telemetry_dirty = True
                        elif str(ev.state or "").upper() in {"", "DONE"}:
                            telemetry.tool_calls_count += 1
                            telemetry_dirty = True

                    if ev.usage:
                        _accumulate_usage(ev.usage, replace=(ev.event_type == "result"))
                        telemetry_dirty = True

                    if ev.event_type == "result" and ev.duration_seconds is not None:
                        telemetry.duration_seconds = ev.duration_seconds
                        telemetry_dirty = True

                    args_preview, output_preview = _preview_tool_payload(ev)
                    category = "system"
                    if ev.event_type == "stderr":
                        category = "stderr"
                    elif ev.is_error or ev.event_type == "error":
                        category = "error"
                    elif ev.tool_name:
                        category = "tool"
                    elif ev.event_type == "result":
                        category = "agent"

                    summary = ev.tool_summary or ev.step or ev.event_type
                    if ev.event_type == "init":
                        summary = (
                            f"Session initialized ({ev.conversation_id[:8]})"
                            if ev.conversation_id
                            else "Session initialized"
                        )
                    elif ev.event_type == "stderr":
                        summary = ev.message or "stderr output"
                    elif ev.event_type == "result":
                        dur_str = (
                            f"{ev.duration_seconds:.2f}s"
                            if ev.duration_seconds is not None
                            else "done"
                        )
                        summary = f"Run finished ({ev.state or 'DONE'}, {dur_str})"

                    await _record_log(
                        {
                            "id": f"ev_{secrets.token_hex(4)}",
                            "timestamp": ev.timestamp,
                            "category": category,
                            "event_type": ev.event_type,
                            "step_index": ev.step_index,
                            "state": ev.state,
                            "tool_name": ev.tool_name,
                            "summary": summary,
                            "duration_seconds": ev.duration_seconds,
                            "usage": ev.usage,
                            "message": ev.message,
                            "args_preview": args_preview,
                            "output_preview": output_preview,
                            "is_error": ev.is_error,
                        }
                    )

                if telemetry_dirty:
                    service.repo.update_job_telemetry(job_id, telemetry)

                await bus.publish(
                    job_id,
                    "step_update",
                    {
                        "job_id": job_id,
                        "event_type": ev.event_type,
                        "step": ev.step,
                        "tool_name": ev.tool_name,
                        "tool_summary": ev.tool_summary,
                        "message": ev.message,
                    },
                )
                snapshot = service.repo.get_job_detail(job_id)
                if snapshot is not None:
                    await bus.publish(job_id, "progress", snapshot.model_dump(mode="json"))

            try:
                result = await runner.run_async(
                    prompt,
                    on_event=_on_event,
                    model=telemetry.model,
                    effort=telemetry.effort,
                    cwd=Path.cwd(),
                    cancel_event=cancel_event,
                )
            except Exception as exc:  # pragma: no cover - defensive guard
                await _flush_agent_buffer()
                service.repo.update_job_status(job_id, "FAILED", error_message=str(exc))
                await _record_log(
                    {
                        "id": f"err_{secrets.token_hex(4)}",
                        "timestamp": datetime.now(UTC).isoformat(),
                        "category": "error",
                        "event_type": "error",
                        "step_index": None,
                        "state": "FAILED",
                        "tool_name": None,
                        "summary": str(exc),
                        "duration_seconds": round(time.monotonic() - started_mono, 3),
                        "usage": None,
                        "message": str(exc),
                        "args_preview": None,
                        "output_preview": None,
                        "is_error": True,
                    }
                )
                await bus.publish(job_id, "error", {"job_id": job_id, "message": str(exc)})
                await bus.close_stream(job_id)
                return

            await _flush_agent_buffer()
            if telemetry.duration_seconds is None:
                telemetry.duration_seconds = round(time.monotonic() - started_mono, 3)

            current = service.repo.get_job(job_id)
            if result.status == "cancelled":
                telemetry.active_section_id = None
                service.repo.update_job_telemetry(job_id, telemetry)
                service.repo.update_job_status(
                    job_id, "CANCELLED", error_message="Cancelled by user."
                )
                await _record_log(
                    {
                        "id": f"sys_{secrets.token_hex(4)}",
                        "timestamp": datetime.now(UTC).isoformat(),
                        "category": "system",
                        "event_type": "system",
                        "step_index": None,
                        "state": "CANCELLED",
                        "tool_name": None,
                        "summary": (
                            "Translation run cancelled by user; completed sections preserved."
                        ),
                        "duration_seconds": telemetry.duration_seconds,
                        "usage": None,
                        "message": None,
                        "args_preview": None,
                        "output_preview": None,
                        "is_error": False,
                    }
                )
                final_detail = service.repo.get_job_detail(job_id)
                await bus.publish(
                    job_id,
                    "done",
                    final_detail.model_dump(mode="json") if final_detail else {"job_id": job_id},
                )
            elif result.status == "completed":
                telemetry.current_stage = "done"
                telemetry.active_section_id = None
                service.repo.update_job_telemetry(job_id, telemetry)
                if current is not None and current.status not in ("COMPLETED", "SKIPPED"):
                    service.repo.update_job_status(job_id, "COMPLETED")
                final_detail = service.repo.get_job_detail(job_id)
                await bus.publish(
                    job_id,
                    "done",
                    final_detail.model_dump(mode="json") if final_detail else {"job_id": job_id},
                )
            else:
                service.repo.update_job_telemetry(job_id, telemetry)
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
                await _record_log(
                    {
                        "id": f"err_{secrets.token_hex(4)}",
                        "timestamp": datetime.now(UTC).isoformat(),
                        "category": "error",
                        "event_type": "error",
                        "step_index": None,
                        "state": mapped_status,
                        "tool_name": None,
                        "summary": result.error_message or f"agy exited with {result.status}",
                        "duration_seconds": telemetry.duration_seconds,
                        "usage": None,
                        "message": result.error_message,
                        "args_preview": None,
                        "output_preview": result.stderr[-2000:] if result.stderr else None,
                        "is_error": True,
                    }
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

    def _schedule_job(
        job_id: str,
        prompt: str,
        *,
        model: str | None = None,
        effort: str | None = None,
        use_lock: bool = False,
    ) -> None:
        if bus.is_running(job_id):
            return
        cancel_ev = asyncio.Event()
        task = asyncio.create_task(
            _run_job_background(
                job_id,
                prompt,
                cancel_event=cancel_ev,
                model=model,
                effort=effort,
                use_lock=use_lock,
            )
        )
        bus.register_task(job_id, task, cancel_event=cancel_ev)

    @app.get("/", response_class=HTMLResponse)
    async def index() -> FileResponse:
        return FileResponse(static_dir / "index.html")

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        runner = make_runner()
        agy_available = runner.is_agy_available()
        version_fn = getattr(runner, "get_agy_version", None)
        mcp_fn = getattr(runner, "is_mcp_registered", None)
        agy_version = await asyncio.to_thread(version_fn) if callable(version_fn) else None
        mcp_registered = await asyncio.to_thread(mcp_fn) if callable(mcp_fn) else agy_available
        return {
            "status": "ok",
            "agy_available": agy_available,
            "agy_version": agy_version,
            "mcp_registered": bool(mcp_registered),
            "active_jobs": bus.active_jobs(),
            "platform": _detect_platform(),
            "frozen": is_frozen_executable(),
            "mcp_command": " ".join(AgyRunner.default_mcp_command()),
            "version": __version__,
        }

    @app.post("/api/setup/register-mcp")
    async def register_mcp(force: bool = False) -> dict[str, Any]:
        runner = make_runner()
        if not runner.is_agy_available():
            raise HTTPException(status_code=400, detail="Official `agy` CLI not found on PATH.")
        ensure_fn = getattr(runner, "ensure_mcp_registered", None)
        mcp_fn = getattr(runner, "is_mcp_registered", None)
        if not callable(ensure_fn):
            return {"ok": True, "mcp_registered": True}
        sig = inspect.signature(ensure_fn)
        if "force" in sig.parameters:
            ok = bool(await asyncio.to_thread(lambda: ensure_fn(force=force)))
        else:
            ok = bool(await asyncio.to_thread(ensure_fn))
        mcp_registered = bool(await asyncio.to_thread(mcp_fn)) if callable(mcp_fn) else ok
        if not ok:
            raise HTTPException(
                status_code=500, detail="Failed to register `agy-translate` MCP server."
            )
        return {"ok": True, "mcp_registered": mcp_registered}

    @app.get("/api/agy/info")
    async def agy_info(refresh: bool = False) -> dict[str, Any]:
        now = time.monotonic()
        cached_payload = agy_info_cache.get("payload")
        if (
            not refresh
            and isinstance(cached_payload, dict)
            and float(agy_info_cache.get("expires_at", 0.0)) > now
        ):
            return cached_payload

        async with agy_info_lock:
            now = time.monotonic()
            cached_payload = agy_info_cache.get("payload")
            if (
                not refresh
                and isinstance(cached_payload, dict)
                and float(agy_info_cache.get("expires_at", 0.0)) > now
            ):
                return cached_payload

            runner = make_runner()
            agy_available = runner.is_agy_available()
            if not agy_available:
                info = AgyRuntimeInfo(agy_available=False)
                return info.model_dump(mode="json")

            version_fn = getattr(runner, "get_agy_version", None)
            models_fn = getattr(runner, "list_models", None)
            usage_fn = getattr(runner, "get_usage", None)

            async def _get_version() -> str | None:
                return await asyncio.to_thread(version_fn) if callable(version_fn) else None

            async def _get_models() -> list[Any]:
                return await asyncio.to_thread(models_fn) if callable(models_fn) else []

            async def _get_usage() -> tuple[list[AgyQuotaGroup], str | None]:
                if callable(usage_fn):
                    return await asyncio.to_thread(usage_fn)
                return [], None

            agy_version, models, usage_tuple = await asyncio.gather(
                _get_version(), _get_models(), _get_usage()
            )
            quota_groups, quota_desc = usage_tuple
            info = AgyRuntimeInfo(
                agy_available=True,
                agy_version=agy_version,
                models=models,
                quota_groups=quota_groups,
                quota_description=quota_desc,
            )
            payload = info.model_dump(mode="json")
            agy_info_cache["payload"] = payload
            agy_info_cache["expires_at"] = time.monotonic() + 60.0
            return payload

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
        model: Annotated[str | None, Form()] = None,
        effort: Annotated[str | None, Form()] = None,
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

        clean_pages = _clean_opt_str(pages)
        clean_model = _clean_opt_str(model)
        clean_effort = _clean_opt_str(effort)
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

        if clean_model or clean_effort:
            service.repo.update_job_telemetry(
                job_id,
                JobTelemetry(model=clean_model, effort=clean_effort),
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
            _schedule_job(job_id, prompt, model=clean_model, effort=clean_effort)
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
        model: Annotated[str | None, Form()] = None,
        effort: Annotated[str | None, Form()] = None,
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

        clean_pages = _clean_opt_str(pages)
        clean_model = _clean_opt_str(model)
        clean_effort = _clean_opt_str(effort)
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
        if clean_model or clean_effort:
            service.repo.update_job_telemetry(
                job_id,
                JobTelemetry(model=clean_model, effort=clean_effort),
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
            _schedule_job(job_id, prompt, model=clean_model, effort=clean_effort)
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
        model: Annotated[str | None, Form()] = None,
        effort: Annotated[str | None, Form()] = None,
        auto_start: Annotated[bool, Form()] = True,
    ) -> dict[str, Any]:
        if not files:
            raise HTTPException(status_code=400, detail="No PDF files uploaded.")

        clean_pages = _clean_opt_str(pages)
        clean_model = _clean_opt_str(model)
        clean_effort = _clean_opt_str(effort)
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
            if clean_model or clean_effort:
                service.repo.update_job_telemetry(
                    job_id,
                    JobTelemetry(model=clean_model, effort=clean_effort),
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
                _schedule_job(
                    job_id,
                    prompt,
                    model=clean_model,
                    effort=clean_effort,
                    use_lock=True,
                )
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
    async def resume_job(
        job_id: str,
        model: Annotated[str | None, Form()] = None,
        effort: Annotated[str | None, Form()] = None,
    ) -> dict[str, Any]:
        detail = service.repo.get_job_detail(job_id)
        if detail is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
        if detail.job.status == "COMPLETED":
            return {"status": "already_completed", "job_id": job_id}

        chosen_model = _clean_opt_str(model) or detail.job.telemetry.model
        chosen_effort = _clean_opt_str(effort) or detail.job.telemetry.effort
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
        _schedule_job(job_id, prompt, model=chosen_model, effort=chosen_effort)
        return {"status": "started", "job_id": job_id}

    @app.post("/api/jobs/{job_id}/cancel")
    async def cancel_job(job_id: str) -> dict[str, Any]:
        detail = service.repo.get_job_detail(job_id)
        if detail is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
        if bus.request_cancel(job_id):
            return {"status": "cancelling", "cancelled": True, "job_id": job_id}
        if detail.job.status in _TERMINAL_STATUSES:
            return {
                "status": detail.job.status.lower(),
                "cancelled": False,
                "job_id": job_id,
            }
        service.repo.update_job_status(job_id, "CANCELLED", error_message="Cancelled by user.")
        updated_detail = service.repo.get_job_detail(job_id)
        await bus.publish(
            job_id,
            "done",
            updated_detail.model_dump(mode="json") if updated_detail else {"job_id": job_id},
        )
        await bus.close_stream(job_id)
        return {"status": "cancelled", "cancelled": True, "job_id": job_id}

    @app.delete("/api/jobs/{job_id}")
    async def delete_job(job_id: str) -> dict[str, Any]:
        detail = service.repo.get_job_detail(job_id)
        if detail is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
        if bus.is_running(job_id):
            raise HTTPException(
                status_code=409,
                detail="Cannot delete an active job; cancel it first.",
            )
        service.repo.delete_job(job_id)
        shutil.rmtree(app_config.job_dir(job_id), ignore_errors=True)
        return {"deleted": True, "job_id": job_id}

    @app.get("/api/jobs/{job_id}/logs", response_model=None)
    async def get_job_logs(job_id: str, download: bool = False) -> Response | dict[str, Any]:
        job = service.repo.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
        log_path = _events_log_path(app_config, job_id)
        if download:
            if log_path.is_file():
                return FileResponse(
                    log_path,
                    media_type="application/x-ndjson",
                    filename=f"{job_id}_agy_events.jsonl",
                )
            return Response(
                content="",
                media_type="application/x-ndjson",
                headers={
                    "Content-Disposition": f'attachment; filename="{job_id}_agy_events.jsonl"'
                },
            )
        return {"job_id": job_id, "logs": _read_log_entries(log_path)}

    @app.get("/api/jobs/{job_id}/sections/{section_id}")
    async def get_section_details(job_id: str, section_id: str) -> dict[str, Any]:
        job = service.repo.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
        section = service.repo.get_section(job_id, section_id)
        if section is None:
            raise HTTPException(status_code=404, detail=f"Section not found: {section_id}")
        chunks = service.repo.get_section_chunk_details(job_id, section_id)
        return {
            "job_id": job_id,
            "section": section.model_dump(mode="json"),
            "chunks": [c.model_dump(mode="json") for c in chunks],
        }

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
            logs = _read_log_entries(_events_log_path(app_config, job_id))
            yield _format_sse("logs_snapshot", {"job_id": job_id, "logs": logs})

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

    def _resolve_pdf_path(job: JobRecord, variant: str) -> Path:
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
        return target_path

    @app.get("/api/jobs/{job_id}/pdf/{variant}")
    async def get_pdf(job_id: str, variant: str, download: bool = False) -> FileResponse:
        job = service.repo.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
        target_path = _resolve_pdf_path(job, variant)
        disposition = "attachment" if download else "inline"
        return FileResponse(
            target_path,
            media_type="application/pdf",
            filename=target_path.name,
            content_disposition_type=disposition,
        )

    @app.get("/api/jobs/{job_id}/pdf/{variant}/meta")
    async def get_pdf_meta(job_id: str, variant: str) -> dict[str, Any]:
        job = service.repo.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
        target_path = _resolve_pdf_path(job, variant)

        def _read_meta() -> tuple[int, list[float]]:
            with pymupdf.open(target_path) as doc:
                ratios = [
                    round(float(p.rect.width / p.rect.height), 4) if p.rect.height else 0.7727
                    for p in doc
                ]
                return int(doc.page_count), ratios

        page_count, aspect_ratios = await asyncio.to_thread(_read_meta)
        return {
            "job_id": job_id,
            "variant": variant,
            "filename": target_path.name,
            "page_count": page_count,
            "page_aspect_ratios": aspect_ratios,
        }

    @app.get("/api/jobs/{job_id}/pdf/{variant}/page/{page_num}")
    async def get_pdf_page_image(
        job_id: str,
        variant: str,
        page_num: int,
        scale: float = 1.5,
    ) -> Response:
        job = service.repo.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
        target_path = _resolve_pdf_path(job, variant)
        clamped_scale = max(0.5, min(3.0, float(scale)))

        def _render_png() -> bytes | None:
            with pymupdf.open(target_path) as doc:
                if page_num < 1 or page_num > doc.page_count:
                    return None
                page = doc.load_page(page_num - 1)
                pix = page.get_pixmap(
                    matrix=pymupdf.Matrix(clamped_scale, clamped_scale),
                    alpha=False,
                )
                return bytes(pix.tobytes("png"))

        png_bytes = await asyncio.to_thread(_render_png)
        if png_bytes is None:
            raise HTTPException(
                status_code=404,
                detail=f"Page {page_num} is out of range for {variant} PDF.",
            )
        return Response(
            content=png_bytes,
            media_type="image/png",
            headers={"Cache-Control": "private, max-age=3600"},
        )

    return app
