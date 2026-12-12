"""Subprocess lifecycle manager and NDJSON stream-json parser for unmodified agy CLI."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

RunOutcomeStatus = Literal[
    "completed",
    "rate_limited",
    "quota_exhausted",
    "failed",
    "cancelled",
]


def _utc_now_iso() -> str:
    return datetime.now(tz=UTC).isoformat()


def is_frozen_executable() -> bool:
    """Return True when running inside a PyInstaller standalone executable."""
    return bool(getattr(sys, "frozen", False))


def resolve_bundled_path(rel_path: str) -> Path | None:
    """Resolve a bundled resource path inside PyInstaller `_MEIPASS` if frozen."""
    if not is_frozen_executable():
        return None
    base = getattr(sys, "_MEIPASS", None)
    if not base:
        return None
    candidate = Path(str(base)) / rel_path
    return candidate if candidate.exists() else None


def sync_bundled_skill(state_dir: Path | None = None) -> Path | None:
    """Copy bundled `paper-translator` SKILL.md into local state dir when frozen."""
    bundled = resolve_bundled_path("skills/paper-translator/SKILL.md")
    if bundled is None:
        return None
    if state_dir is None:
        from agy_translate.config import AppConfig

        target_root = AppConfig().state_dir
    else:
        target_root = state_dir
    dest = target_root / "skills" / "paper-translator" / "SKILL.md"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(bundled, dest)
    return dest


def resolve_skill_reference() -> str:
    """Return workspace skill path when present, else synced bundled skill path."""
    repo_skill = Path.cwd() / ".gemini" / "skills" / "paper-translator" / "SKILL.md"
    if repo_skill.is_file():
        return ".gemini/skills/paper-translator/SKILL.md"
    synced = sync_bundled_skill()
    if synced is not None:
        return str(synced)
    return ".gemini/skills/paper-translator/SKILL.md"


def resolve_agy_binary(agy_binary: str = "agy") -> str | None:
    """Locate `agy` on PATH or well-known OS install paths for GUI double-click launches."""
    found = shutil.which(agy_binary)
    if found:
        return found
    if agy_binary != "agy":
        return None

    home = Path.home()
    candidates: list[Path] = []
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            candidates.extend(
                [
                    Path(local_app) / "Programs" / "antigravity" / "agy.exe",
                    Path(local_app) / "antigravity" / "agy.exe",
                ]
            )
        candidates.extend(
            [
                home / ".local" / "bin" / "agy.exe",
                home / ".antigravity" / "bin" / "agy.exe",
            ]
        )
    else:
        candidates.extend(
            [
                Path("/opt/homebrew/bin/agy"),
                Path("/usr/local/bin/agy"),
                home / ".local" / "bin" / "agy",
                home / ".antigravity" / "bin" / "agy",
            ]
        )

    for candidate in candidates:
        if candidate.is_file() and (sys.platform == "win32" or os.access(candidate, os.X_OK)):
            return str(candidate)
    return None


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
    timestamp: str = Field(default_factory=_utc_now_iso)
    conversation_id: str | None = None
    step_index: int | None = None
    step_type: str | None = None
    state: str | None = None
    tool_name: str | None = None
    tool_summary: str | None = None
    duration_seconds: float | None = None
    usage: dict[str, int] | None = None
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


class AgyModelEffortOption(BaseModel):
    """Single reasoning-effort variant belonging to an `agy` model family."""

    effort: str
    label: str
    model_id: str


class AgyModelFamily(BaseModel):
    """Logical model family parsed from `agy models`, grouping effort tiers."""

    id: str
    name: str
    default_model_id: str
    efforts: list[AgyModelEffortOption] = Field(default_factory=list)


class AgyQuotaBucket(BaseModel):
    """Single rate-limit window bucket returned by `agy usage --json`."""

    id: str
    name: str
    window: str
    remaining_fraction: float
    remaining_percent: int
    reset_time: str | None = None
    description: str | None = None


class AgyQuotaGroup(BaseModel):
    """Quota group (e.g. Gemini Models, Claude and GPT models) from `agy usage`."""

    name: str
    description: str | None = None
    buckets: list[AgyQuotaBucket] = Field(default_factory=list)


class AgyRuntimeInfo(BaseModel):
    """Live model catalog and account quota summary retrieved from `agy` CLI."""

    agy_available: bool
    agy_version: str | None = None
    models: list[AgyModelFamily] = Field(default_factory=list)
    quota_groups: list[AgyQuotaGroup] = Field(default_factory=list)
    quota_description: str | None = None
    fetched_at: str = Field(default_factory=_utc_now_iso)
    error: str | None = None


_EFFORT_ORDER: dict[str, int] = {
    "none": 0,
    "low": 1,
    "medium": 2,
    "high": 3,
    "xhigh": 4,
    "max": 5,
}
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_MODEL_LINE_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._:-]+)(?:\t+|\s{2,})(.+?)\s*$")
_EFFORT_LABEL_RE = re.compile(r"\s*\((None|Low|Medium|High|XHigh|Max)\)\s*$", re.IGNORECASE)


def parse_agy_models_output(raw_output: str) -> list[AgyModelFamily]:
    """Parse `agy models` stdout into grouped model families with sorted effort tiers."""
    cleaned = _ANSI_RE.sub("", raw_output)
    families: dict[str, AgyModelFamily] = {}
    order: list[str] = []

    for segment in re.split(r"[\r\n]+", cleaned):
        line = segment.strip()
        if not line:
            continue
        match = _MODEL_LINE_RE.match(line)
        if match is None:
            continue
        model_id = match.group(1).strip()
        display_label = match.group(2).strip()

        effort_match = _EFFORT_LABEL_RE.search(display_label)
        effort_key = effort_match.group(1).lower() if effort_match else None
        id_suffix = f"-{effort_key}" if effort_key else None

        if (
            effort_match is not None
            and effort_key in _EFFORT_ORDER
            and id_suffix is not None
            and model_id.lower().endswith(id_suffix)
        ):
            family_id = model_id[: -len(id_suffix)]
            family_name = display_label[: effort_match.start()].strip()
            effort_label = effort_match.group(1)
            if family_id not in families:
                families[family_id] = AgyModelFamily(
                    id=family_id,
                    name=family_name,
                    default_model_id=model_id,
                    efforts=[],
                )
                order.append(family_id)
            fam = families[family_id]
            if not any(opt.model_id == model_id for opt in fam.efforts):
                fam.efforts.append(
                    AgyModelEffortOption(
                        effort=effort_key,
                        label=effort_label,
                        model_id=model_id,
                    )
                )
        else:
            if model_id not in families:
                families[model_id] = AgyModelFamily(
                    id=model_id,
                    name=display_label,
                    default_model_id=model_id,
                    efforts=[],
                )
                order.append(model_id)

    result: list[AgyModelFamily] = []
    for fid in order:
        fam = families[fid]
        if fam.efforts:
            fam.efforts.sort(key=lambda opt: _EFFORT_ORDER.get(opt.effort, 99))
            preferred = next((o.model_id for o in fam.efforts if o.effort == "medium"), None)
            if preferred is None:
                preferred = next((o.model_id for o in fam.efforts if o.effort == "high"), None)
            fam.default_model_id = preferred or fam.efforts[0].model_id
        result.append(fam)
    return result


def parse_agy_usage_json(raw_output: str) -> tuple[list[AgyQuotaGroup], str | None]:
    """Parse `agy usage --json` stdout into quota groups and summary description."""
    cleaned = _ANSI_RE.sub("", raw_output).strip()
    start_idx = cleaned.find("{")
    if start_idx < 0:
        return [], None
    try:
        payload = json.loads(cleaned[start_idx:])
    except json.JSONDecodeError:
        return [], None
    if not isinstance(payload, dict):
        return [], None

    command_obj = payload.get("command")
    data_obj = command_obj.get("data") if isinstance(command_obj, dict) else None
    if not isinstance(data_obj, dict):
        return [], None

    raw_desc = data_obj.get("description")
    description = str(raw_desc) if isinstance(raw_desc, str) and raw_desc.strip() else None

    groups_raw = data_obj.get("groups")
    if not isinstance(groups_raw, list):
        return [], description

    groups: list[AgyQuotaGroup] = []
    for grp in groups_raw:
        if not isinstance(grp, dict):
            continue
        grp_name = str(grp.get("name") or "").strip()
        if not grp_name:
            continue
        grp_desc_raw = grp.get("description")
        grp_desc = (
            str(grp_desc_raw) if isinstance(grp_desc_raw, str) and grp_desc_raw.strip() else None
        )
        buckets: list[AgyQuotaBucket] = []
        raw_buckets = grp.get("buckets")
        if isinstance(raw_buckets, list):
            for b in raw_buckets:
                if not isinstance(b, dict):
                    continue
                frac_raw = b.get("remaining_fraction", 0.0)
                frac = float(frac_raw) if isinstance(frac_raw, (int, float)) else 0.0
                pct = max(0, min(100, round(frac * 100)))
                reset_raw = b.get("reset_time")
                b_desc_raw = b.get("description")
                buckets.append(
                    AgyQuotaBucket(
                        id=str(b.get("id") or ""),
                        name=str(b.get("name") or ""),
                        window=str(b.get("window") or ""),
                        remaining_fraction=frac,
                        remaining_percent=pct,
                        reset_time=(
                            str(reset_raw) if isinstance(reset_raw, str) and reset_raw else None
                        ),
                        description=(
                            str(b_desc_raw)
                            if isinstance(b_desc_raw, str) and b_desc_raw.strip()
                            else None
                        ),
                    )
                )
        groups.append(AgyQuotaGroup(name=grp_name, description=grp_desc, buckets=buckets))
    return groups, description


def _coerce_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _coerce_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _extract_usage(raw_usage: Any) -> dict[str, int] | None:
    if not isinstance(raw_usage, dict):
        return None
    parsed: dict[str, int] = {}
    for key, val in raw_usage.items():
        coerced = _coerce_int(val)
        if coerced is not None:
            parsed[str(key)] = coerced
    return parsed or None


def _parse_json_dict(raw_text: str | None) -> dict[str, Any] | None:
    if not raw_text:
        return None
    stripped = raw_text.strip()
    if not stripped.startswith("{"):
        return None
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _build_mcp_tool_summary(
    *,
    tool_short: str,
    server_name: str,
    args: dict[str, Any],
    output_text: str | None,
    state: str | None,
) -> str:
    prefix = f"{server_name}/{tool_short}" if server_name else tool_short
    out_data = _parse_json_dict(output_text)
    is_done = str(state or "").upper() == "DONE"

    if tool_short == "inspect_pdf":
        if is_done and out_data:
            pages = out_data.get("page_count")
            lang = out_data.get("detected_language")
            parts: list[str] = []
            if pages is not None:
                parts.append(f"{pages} pages")
            if lang:
                parts.append(f"lang={lang}")
            if parts:
                return f"{prefix} -> {', '.join(parts)}"
        pdf_val = args.get("pdf_path")
        if isinstance(pdf_val, str) and pdf_val:
            return f"{prefix} ({Path(pdf_val).name})"
        return prefix

    if tool_short == "extract_ir_and_outline":
        if is_done and out_data:
            sections = out_data.get("sections")
            if isinstance(sections, list):
                return f"{prefix} -> {len(sections)} sections"
        job_id = args.get("job_id")
        return f"{prefix} ({job_id})" if job_id else prefix

    if tool_short == "get_section_chunks":
        sec_id = args.get("section_id")
        label = f"{prefix} ({sec_id})" if sec_id else prefix
        if is_done and out_data and isinstance(out_data.get("chunks"), list):
            return f"{label} -> {len(out_data['chunks'])} chunks"
        return label

    if tool_short == "save_translated_section":
        sec_id = args.get("section_id")
        translations = args.get("translations")
        detail_parts = [str(sec_id)] if sec_id else []
        if isinstance(translations, list):
            detail_parts.append(f"{len(translations)} chunks")
        label = f"{prefix} ({', '.join(detail_parts)})" if detail_parts else prefix
        if is_done and out_data:
            if out_data.get("saved") or out_data.get("ok"):
                return f"{label} -> saved"
            if out_data.get("error"):
                return f"{label} -> error"
        return label

    if tool_short == "render_translated_pdf":
        mode = args.get("output_mode")
        label = f"{prefix} ({mode})" if mode else prefix
        if is_done and out_data and out_data.get("outputs"):
            return f"{label} -> rendered"
        return label

    sec_or_job = args.get("section_id") or args.get("job_id")
    return f"{prefix} ({sec_or_job})" if sec_or_job else prefix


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
    conversation_id: str | None = (
        str(payload["conversation_id"]) if payload.get("conversation_id") is not None else None
    )
    step_index: int | None = None
    step_type: str | None = None
    state: str | None = None
    tool_name: str | None = None
    tool_summary: str | None = None
    duration_seconds: float | None = None
    usage: dict[str, int] | None = None

    if event_type == "init":
        init_obj = payload.get("init")
        if (
            isinstance(init_obj, dict)
            and conversation_id is None
            and init_obj.get("conversation_id")
        ):
            conversation_id = str(init_obj["conversation_id"])
    elif event_type == "step_update" and isinstance(payload.get("step_update"), dict):
        su = payload["step_update"]
        if su.get("conversation_id") is not None:
            conversation_id = str(su["conversation_id"])
        step_index = _coerce_int(su.get("step_index"))
        raw_step_type = su.get("step_type")
        step_type = str(raw_step_type) if raw_step_type is not None else None
        raw_state = su.get("state")
        state = str(raw_state) if raw_state is not None else None
        duration_seconds = _coerce_float(su.get("duration_seconds"))
        usage = _extract_usage(su.get("usage"))

        raw_tool_name = su.get("tool_name") or su.get("tool")
        tool_info = su.get("tool_info") if isinstance(su.get("tool_info"), dict) else None
        if raw_tool_name == "call_mcp_tool" and tool_info is not None:
            raw_params = tool_info.get("parameters")
            params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
            server_name = str(params.get("ServerName") or "").strip()
            mcp_tool = str(params.get("ToolName") or "").strip()
            raw_args = params.get("Arguments")
            mcp_args: dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}
            unwrapped = (
                f"{server_name}/{mcp_tool}"
                if server_name and mcp_tool
                else (mcp_tool or "call_mcp_tool")
            )
            tool_name = unwrapped
            step = f"{unwrapped}:{state}" if state else unwrapped
            output_val = tool_info.get("output")
            output_str = str(output_val) if output_val is not None else None
            tool_summary = _build_mcp_tool_summary(
                tool_short=mcp_tool or unwrapped,
                server_name=server_name,
                args=mcp_args,
                output_text=output_str,
                state=state,
            )
            if tool_info.get("error") is not None:
                message = str(tool_info["error"])
        elif raw_tool_name:
            tool_name = str(raw_tool_name)
            step = f"{tool_name}:{state}" if state else tool_name
            tool_summary = tool_name
        elif step_type:
            step = f"{step_type}:{state}" if state else step_type

        if message is None:
            msg_val = su.get("text_delta") or su.get("message") or su.get("error")
            message = str(msg_val) if msg_val is not None else None
        is_err = bool(su.get("is_error") or str(state or "").upper() in {"ERROR", "FAILED"})
    elif event_type == "result" and isinstance(payload.get("result"), dict):
        res = payload["result"]
        if res.get("conversation_id") is not None:
            conversation_id = str(res["conversation_id"])
        duration_seconds = _coerce_float(res.get("duration_seconds"))
        usage = _extract_usage(res.get("usage"))
        msg_val = res.get("response") or res.get("error") or res.get("message")
        message = str(msg_val) if msg_val is not None else None
        res_status = str(res.get("status") or "").upper()
        state = res_status or None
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
        conversation_id=conversation_id,
        step_index=step_index,
        step_type=step_type,
        state=state,
        tool_name=tool_name,
        tool_summary=tool_summary,
        duration_seconds=duration_seconds,
        usage=usage,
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
    skill_ref = resolve_skill_reference()
    return (
        f"Follow the paper-translator workflow ({skill_ref}) "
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
    skill_ref = resolve_skill_reference()
    return (
        "Resume an interrupted translation job following the paper-translator workflow "
        f"({skill_ref}) using the local agy-translate MCP tools.\n"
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

    def resolved_agy_binary(self) -> str | None:
        """Resolve executable path for the configured `agy` binary."""
        return resolve_agy_binary(self.agy_binary)

    def is_agy_available(self) -> bool:
        """Return True if the `agy` CLI binary is discoverable on PATH or standard paths."""
        return self.resolved_agy_binary() is not None

    def get_agy_version(self) -> str | None:
        """Return the installed `agy --version` string if available."""
        resolved = self.resolved_agy_binary()
        if resolved is None:
            return None
        try:
            proc = subprocess.run(
                [resolved, "--version"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if proc.returncode != 0:
            return None
        raw = proc.stdout.strip() or proc.stderr.strip()
        if not raw:
            return None
        return raw.splitlines()[0].strip()

    def list_models(self) -> list[AgyModelFamily]:
        """Fetch available model families and effort variants via `agy models`."""
        resolved = self.resolved_agy_binary()
        if resolved is None:
            return []
        try:
            proc = subprocess.run(
                [resolved, "models"],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return []
        if proc.returncode != 0:
            return []
        return parse_agy_models_output(proc.stdout)

    def get_usage(self) -> tuple[list[AgyQuotaGroup], str | None]:
        """Fetch account quota groups via `agy usage --json`."""
        resolved = self.resolved_agy_binary()
        if resolved is None:
            return [], None
        try:
            proc = subprocess.run(
                [resolved, "usage", "--json"],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return [], None
        if proc.returncode != 0:
            return [], None
        return parse_agy_usage_json(proc.stdout)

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

    @staticmethod
    def default_mcp_command() -> list[str]:
        """Return the argv list needed by `agy mcp add` to start the local MCP server."""
        if is_frozen_executable():
            return [str(Path(sys.executable).resolve()), "mcp"]
        return [str(AgyRunner.default_mcp_binary())]

    def is_mcp_registered(self, server_name: str = "agy-translate") -> bool:
        """Return True if the given MCP server name appears in `agy mcp list`."""
        resolved = self.resolved_agy_binary()
        if resolved is None:
            return False
        proc = subprocess.run(
            [resolved, "mcp", "list"],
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
        *,
        force: bool = False,
    ) -> bool:
        """Register the local MCP stdio server via `agy mcp add` if not configured."""
        resolved = self.resolved_agy_binary()
        if resolved is None:
            return False
        already = self.is_mcp_registered(server_name)
        if already and not force:
            return True
        if already and force:
            subprocess.run(
                [resolved, "mcp", "remove", server_name],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        mcp_cmd = [str(command_path)] if command_path is not None else self.default_mcp_command()
        proc = subprocess.run(
            [resolved, "mcp", "add", server_name, *mcp_cmd],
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
        agy_bin = self.resolved_agy_binary() or self.agy_binary
        cmd = build_agy_command(prompt, agy_binary=agy_bin, model=model, effort=effort)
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
        cancel_event: asyncio.Event | None = None,
    ) -> AgyRunResult:
        """Run `agy` asynchronously, streaming NDJSON stdout and stderr lines."""
        if cancel_event is not None and cancel_event.is_set():
            return AgyRunResult(
                exit_code=-1,
                status="cancelled",
                events=[],
                stderr="",
                error_message="Cancelled by user",
            )

        agy_bin = self.resolved_agy_binary() or self.agy_binary
        cmd = build_agy_command(prompt, agy_binary=agy_bin, model=model, effort=effort)
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(cwd) if cwd else None,
        )

        events: list[StreamEvent] = []
        stderr_lines: list[str] = []
        cancelled = False

        async def _emit(ev: StreamEvent) -> None:
            events.append(ev)
            if on_event is not None:
                maybe_coro = on_event(ev)
                if asyncio.iscoroutine(maybe_coro):
                    await maybe_coro

        async def _read_stdout() -> None:
            assert proc.stdout is not None
            while True:
                line_bytes = await proc.stdout.readline()
                if not line_bytes:
                    break
                line = line_bytes.decode("utf-8", errors="replace")
                ev = parse_ndjson_line(line)
                if ev is not None:
                    await _emit(ev)

        async def _read_stderr() -> None:
            assert proc.stderr is not None
            while True:
                line_bytes = await proc.stderr.readline()
                if not line_bytes:
                    break
                line = line_bytes.decode("utf-8", errors="replace")
                stderr_lines.append(line)
                stripped = line.rstrip("\r\n")
                if stripped:
                    await _emit(
                        StreamEvent(
                            event_type="stderr",
                            raw={"line": stripped},
                            message=stripped,
                            is_error=False,
                        )
                    )

        async def _watch_cancel() -> None:
            nonlocal cancelled
            if cancel_event is None:
                return
            await cancel_event.wait()
            cancelled = True
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=3.0)
                except TimeoutError:
                    if proc.returncode is None:
                        proc.kill()

        cancel_task: asyncio.Task[None] | None = None
        if cancel_event is not None:
            cancel_task = asyncio.create_task(_watch_cancel())

        try:
            await asyncio.gather(_read_stdout(), _read_stderr())
            exit_code = await proc.wait()
        finally:
            if cancel_task is not None and not cancel_task.done():
                cancel_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await cancel_task

        stderr_text = "".join(stderr_lines)
        if cancelled:
            return AgyRunResult(
                exit_code=exit_code,
                status="cancelled",
                events=events,
                stderr=stderr_text,
                error_message="Cancelled by user",
            )

        status, err_msg = classify_failure(exit_code, stderr_text, events)
        return AgyRunResult(
            exit_code=exit_code,
            status=status,
            events=events,
            stderr=stderr_text,
            error_message=err_msg,
        )
