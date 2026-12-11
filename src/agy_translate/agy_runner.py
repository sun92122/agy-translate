"""Subprocess lifecycle manager and NDJSON stream-json parser for unmodified agy CLI."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import sys
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

RunOutcomeStatus = Literal["completed", "rate_limited", "quota_exhausted", "failed"]

MCP_TOOL_NAMES: tuple[str, ...] = (
    "inspect_pdf",
    "extract_ir_and_outline",
    "get_section_chunks",
    "save_translated_section",
    "render_translated_pdf",
)
SCOPED_ALLOW_RULES: list[str] = [f"mcp(agy-translate/{name})" for name in MCP_TOOL_NAMES]


class StreamEvent(BaseModel):
    """Parsed NDJSON event emitted by `agy --output-format stream-json`."""

    event_type: str
    raw: dict[str, Any] = Field(default_factory=dict)
    message: str | None = None
    step: str | None = None
    is_error: bool = False


class AgyRunResult(BaseModel):
    """Result summary from an `agy` subprocess execution."""

    exit_code: int
    status: RunOutcomeStatus
    events: list[StreamEvent] = Field(default_factory=list)
    stderr: str = ""
    error_message: str | None = None


def parse_ndjson_line(line: str) -> StreamEvent | None:
    """Parse one NDJSON line from `agy --output-format stream-json` safely."""
    stripped = line.strip()
    if not stripped:
        return None
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None

    raw_type = str(payload.get("type") or payload.get("event") or "unknown").lower()
    known = {"init", "step_update", "result", "error"}
    event_type = raw_type if raw_type in known else "unknown"

    message: str | None = None
    step: str | None = None
    is_err = False

    if event_type == "step_update" and isinstance(payload.get("step_update"), dict):
        su = payload["step_update"]
        tool_name = su.get("tool_name") or su.get("tool")
        step_type = su.get("step_type")
        state = su.get("state")
        if tool_name:
            step = f"{tool_name}:{state}" if state else str(tool_name)
        elif step_type:
            step = f"{step_type}:{state}" if state else str(step_type)
        msg_val = su.get("text_delta") or su.get("message") or su.get("error")
        message = str(msg_val) if msg_val is not None else None
        is_err = bool(su.get("is_error") or str(state or "").upper() in {"ERROR", "FAILED"})
    elif event_type == "result" and isinstance(payload.get("result"), dict):
        res = payload["result"]
        msg_val = res.get("response") or res.get("error") or res.get("message")
        message = str(msg_val) if msg_val is not None else None
        res_status = str(res.get("status") or "").upper()
        is_err = bool(res_status and res_status not in {"SUCCESS", "OK", "COMPLETED"})
    else:
        msg_val = payload.get("message") or payload.get("text") or payload.get("output")
        message = str(msg_val) if msg_val is not None else None
        step_val = payload.get("step") or payload.get("tool") or payload.get("status")
        step = str(step_val) if step_val is not None else None
        is_err = bool(
            payload.get("is_error")
            or event_type == "error"
            or str(payload.get("status", "")).lower() in {"error", "failed"}
        )

    return StreamEvent(
        event_type=event_type,
        raw=payload,
        message=message,
        step=step,
        is_error=is_err,
    )


def classify_failure(
    exit_code: int,
    stderr: str,
    events: list[StreamEvent],
) -> tuple[RunOutcomeStatus, str | None]:
    """Classify subprocess failure into rate_limited, quota_exhausted, or failed."""
    if exit_code == 0 and not any(ev.is_error and ev.event_type == "error" for ev in events):
        return "completed", None

    error_parts: list[str] = []
    if stderr.strip():
        error_parts.append(stderr.strip())
    for ev in events:
        if ev.is_error and ev.message:
            error_parts.append(ev.message)
    combined = "\n".join(error_parts)
    lowered = combined.lower()

    if any(tok in lowered for tok in ("429", "rate limit", "rate_limit", "too many requests")):
        return "rate_limited", combined or "Rate limit (429) encountered from agy."
    if any(tok in lowered for tok in ("quota", "resource_exhausted", "weekly limit")):
        return "quota_exhausted", combined or "Antigravity quota exhausted."
    return "failed", combined or f"agy exited with code {exit_code}."


def build_translation_prompt(
    *,
    pdf_path: Path,
    target_lang: str,
    output_mode: str,
    output_dir: Path | None = None,
    force_translate: bool = False,
    translate_references: bool = False,
    translate_tables: bool = True,
    translate_captions: bool = True,
    pages: str | None = None,
    job_id: str | None = None,
) -> str:
    """Build a single high-level task prompt for `agy` driving the paper-translator skill."""
    out_dir_clause = (
        f'output_dir: "{output_dir.resolve()}"'
        if output_dir is not None
        else "default job output directory (omit output_dir or pass null)"
    )
    job_clause = (
        f"Existing pre-inspected job_id is '{job_id}'. Start from Step 2 (extract_ir_and_outline) "
        f"unless Step 1 inspection is still needed.\n"
        if job_id
        else ""
    )
    pages_clause = f', pages="{pages}"' if pages else ""
    return (
        "Follow the paper-translator workflow (.gemini/skills/paper-translator/SKILL.md) "
        "using the local agy-translate MCP tools "
        "(inspect_pdf, extract_ir_and_outline, get_section_chunks, "
        "save_translated_section, render_translated_pdf).\n"
        f"{job_clause}"
        f"PDF path: {pdf_path.resolve()}\n"
        f"Target language: {target_lang}\n"
        f"Output mode: {output_mode}\n"
        f"Output directory: {out_dir_clause}\n"
        f"Options: force_translate={str(force_translate).lower()}, "
        f"translate_references={str(translate_references).lower()}, "
        f"translate_tables={str(translate_tables).lower()}, "
        f"translate_captions={str(translate_captions).lower()}{pages_clause}.\n"
        "Inspect translatability first, build a consistent domain glossary, translate all "
        "PENDING sections preserving every {vN} placeholder verbatim, and render the final PDF."
    )


def build_resume_prompt(
    *,
    job_id: str,
    output_mode: str,
    output_dir: Path | None = None,
) -> str:
    """Build a high-level prompt instructing `agy` to resume a persisted translation job."""
    out_dir_clause = (
        f'output_dir: "{output_dir.resolve()}"'
        if output_dir is not None
        else "default job output directory"
    )
    return (
        "Resume an interrupted translation job following the paper-translator workflow "
        "(.gemini/skills/paper-translator/SKILL.md) using the local agy-translate MCP tools.\n"
        f"Job ID: {job_id}\n"
        "1. Call extract_ir_and_outline(job_id) to inspect outline and section statuses.\n"
        "2. Translate ONLY PENDING or FAILED sections (skip SKIPPED and TRANSLATED).\n"
        "3. Preserve all {vN} placeholders verbatim and follow the persisted glossary.\n"
        f"4. Once all pending sections are saved, call render_translated_pdf(job_id='{job_id}', "
        f"output_mode='{output_mode}', {out_dir_clause})."
    )


def build_agy_command(
    prompt: str,
    *,
    agy_binary: str = "agy",
    model: str | None = None,
    effort: str | None = None,
    use_scoped_settings: bool = True,
) -> list[str]:
    """Construct the unmodified official `agy` CLI command (never skipping permissions)."""
    cmd = [agy_binary, "-p", prompt, "--output-format", "stream-json"]
    if use_scoped_settings:
        settings_payload = json.dumps({"permissions": {"allow": SCOPED_ALLOW_RULES}})
        cmd.extend(["--settings", settings_payload])
    if model:
        cmd.extend(["--model", model])
    if effort:
        cmd.extend(["--effort", effort])
    return cmd


class AgyRunner:
    """Lifecycle wrapper for invoking the unmodified official `agy` binary."""

    def __init__(self, agy_binary: str = "agy") -> None:
        self.agy_binary = agy_binary

    def is_agy_available(self) -> bool:
        """Return True if the `agy` CLI binary is discoverable on PATH."""
        return shutil.which(self.agy_binary) is not None

    @staticmethod
    def default_mcp_binary() -> Path:
        """Resolve the agy-translate-mcp binary path alongside the current Python."""
        candidate = Path(sys.executable).parent / "agy-translate-mcp"
        if candidate.exists():
            return candidate.resolve()
        on_path = shutil.which("agy-translate-mcp")
        if on_path:
            return Path(on_path).resolve()
        return candidate.resolve()

    def is_mcp_registered(self, server_name: str = "agy-translate") -> bool:
        """Return True if the given MCP server name appears in `agy mcp list`."""
        if not self.is_agy_available():
            return False
        proc = subprocess.run(
            [self.agy_binary, "mcp", "list"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        return proc.returncode == 0 and server_name in proc.stdout

    def ensure_mcp_registered(
        self,
        server_name: str = "agy-translate",
        command_path: Path | None = None,
    ) -> bool:
        """Register the local MCP stdio server via `agy mcp add` if not already configured."""
        if not self.is_agy_available():
            return False
        if self.is_mcp_registered(server_name):
            return True
        target_cmd = command_path or self.default_mcp_binary()
        proc = subprocess.run(
            [self.agy_binary, "mcp", "add", server_name, str(target_cmd)],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        return proc.returncode == 0

    def run(
        self,
        prompt: str,
        *,
        on_event: Callable[[StreamEvent], None] | None = None,
        model: str | None = None,
        effort: str | None = None,
        cwd: Path | None = None,
    ) -> AgyRunResult:
        """Run `agy` synchronously, streaming NDJSON events from stdout."""
        cmd = build_agy_command(prompt, agy_binary=self.agy_binary, model=model, effort=effort)
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(cwd) if cwd else None,
            bufsize=1,
        )

        stderr_chunks: list[str] = []

        def _drain_stderr() -> None:
            assert proc.stderr is not None
            stderr_chunks.append(proc.stderr.read())

        stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
        stderr_thread.start()

        events: list[StreamEvent] = []
        assert proc.stdout is not None
        for line in proc.stdout:
            ev = parse_ndjson_line(line)
            if ev is not None:
                events.append(ev)
                if on_event is not None:
                    on_event(ev)

        exit_code = proc.wait()
        stderr_thread.join(timeout=5.0)
        stderr_text = "".join(stderr_chunks)
        status, err_msg = classify_failure(exit_code, stderr_text, events)

        return AgyRunResult(
            exit_code=exit_code,
            status=status,
            events=events,
            stderr=stderr_text,
            error_message=err_msg,
        )

    async def run_async(
        self,
        prompt: str,
        *,
        on_event: Callable[[StreamEvent], Awaitable[None] | None] | None = None,
        model: str | None = None,
        effort: str | None = None,
        cwd: Path | None = None,
    ) -> AgyRunResult:
        """Run `agy` asynchronously, streaming NDJSON events from stdout."""
        cmd = build_agy_command(prompt, agy_binary=self.agy_binary, model=model, effort=effort)
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(cwd) if cwd else None,
        )

        events: list[StreamEvent] = []

        async def _read_stdout() -> None:
            assert proc.stdout is not None
            while True:
                line_bytes = await proc.stdout.readline()
                if not line_bytes:
                    break
                line = line_bytes.decode("utf-8", errors="replace")
                ev = parse_ndjson_line(line)
                if ev is not None:
                    events.append(ev)
                    if on_event is not None:
                        maybe_coro = on_event(ev)
                        if asyncio.iscoroutine(maybe_coro):
                            await maybe_coro

        async def _read_stderr() -> str:
            assert proc.stderr is not None
            data = await proc.stderr.read()
            return data.decode("utf-8", errors="replace")

        _, stderr_text = await asyncio.gather(_read_stdout(), _read_stderr())
        exit_code = await proc.wait()
        status, err_msg = classify_failure(exit_code, stderr_text, events)

        return AgyRunResult(
            exit_code=exit_code,
            status=status,
            events=events,
            stderr=stderr_text,
            error_message=err_msg,
        )
