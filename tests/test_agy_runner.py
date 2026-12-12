"""Tests for agy_runner NDJSON parsing, failure classification, and ToS command safety."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from agy_translate.agy_runner import (
    AgyRunner,
    StreamEvent,
    build_agy_command,
    build_resume_prompt,
    build_translation_prompt,
    classify_failure,
    parse_agy_models_output,
    parse_agy_usage_json,
    parse_ndjson_line,
)


def test_parse_ndjson_line_variants() -> None:
    ev_init = parse_ndjson_line('{"type": "init", "session_id": "s1"}')
    assert ev_init is not None
    assert ev_init.event_type == "init"

    ev_step = parse_ndjson_line('{"type": "step_update", "step": "extract_ir_and_outline"}')
    assert ev_step is not None
    assert ev_step.event_type == "step_update"
    assert ev_step.step == "extract_ir_and_outline"

    ev_res = parse_ndjson_line('{"type": "result", "message": "Completed"}')
    assert ev_res is not None
    assert ev_res.event_type == "result"
    assert ev_res.message == "Completed"

    # Real agy 1.5.29 nested NDJSON event formats
    agy_init = parse_ndjson_line(
        '{"event":"init","conversation_id":"c1","init":{"permission_mode":"request-review"}}'
    )
    assert agy_init is not None
    assert agy_init.event_type == "init"

    agy_step = parse_ndjson_line(
        '{"event":"step_update","step_update":{"step_index":1,"state":"ACTIVE",'
        '"step_type":"mcp_tool","tool_name":"inspect_pdf"}}'
    )
    assert agy_step is not None
    assert agy_step.event_type == "step_update"
    assert agy_step.step == "inspect_pdf:ACTIVE"

    agy_res = parse_ndjson_line(
        '{"event":"result","result":{"status":"SUCCESS","response":"Done!"}}'
    )
    assert agy_res is not None
    assert agy_res.event_type == "result"
    assert agy_res.message == "Done!"
    assert agy_res.is_error is False

    assert parse_ndjson_line("not valid json") is None
    assert parse_ndjson_line("") is None


def test_classify_failure_rate_limit_and_quota() -> None:
    status_429, _ = classify_failure(1, "HTTP 429 Too Many Requests", [])
    assert status_429 == "rate_limited"

    status_quota, _ = classify_failure(
        1,
        "",
        [
            StreamEvent(
                event_type="error", message="RESOURCE_EXHAUSTED: weekly limit", is_error=True
            )
        ],
    )
    assert status_quota == "quota_exhausted"

    status_ok, err = classify_failure(0, "", [])
    assert status_ok == "completed"
    assert err is None


def test_build_agy_command_tos_compliance(tmp_path: Path) -> None:
    prompt = build_translation_prompt(
        pdf_path=tmp_path / "paper.pdf",
        target_lang="zh-TW",
        output_mode="bilingual",
    )
    cmd = build_agy_command(prompt, model="gemini-2.5-pro", effort="high")
    assert cmd[0] == "agy"
    assert "--output-format" in cmd
    assert "stream-json" in cmd
    assert "--settings" in cmd
    settings_idx = cmd.index("--settings") + 1
    assert "mcp(agy-translate/inspect_pdf)" in cmd[settings_idx]
    assert "--dangerously-skip-permissions" not in cmd

    resume_prompt = build_resume_prompt(job_id="job_123", output_mode="mono")
    assert "job_123" in resume_prompt
    assert "extract_ir_and_outline" in resume_prompt


def test_agy_runner_executes_stream_json_subprocess(tmp_path: Path) -> None:
    fake_agy = tmp_path / "fake_agy.py"
    fake_agy.write_text(
        "\n".join(
            [
                "import json, sys",
                "print(json.dumps({'type': 'init'}), flush=True)",
                "print(json.dumps({'type': 'step_update', 'step': 'inspect_pdf'}), flush=True)",
                "print(json.dumps({'type': 'result', 'message': 'Done'}), flush=True)",
            ]
        ),
        encoding="utf-8",
    )
    wrapper = tmp_path / "fake-agy"
    wrapper.write_text(f'#!/bin/sh\nexec {sys.executable} {fake_agy} "$@"\n', encoding="utf-8")
    wrapper.chmod(0o755)

    runner = AgyRunner(agy_binary=str(wrapper))
    assert runner.is_agy_available() is True
    seen: list[StreamEvent] = []
    res = runner.run("Translate paper", on_event=seen.append)
    assert res.status == "completed"
    assert len(seen) == 3
    assert seen[1].step == "inspect_pdf"


def test_parse_ndjson_line_unwraps_call_mcp_tool_telemetry() -> None:
    line = json.dumps(
        {
            "event": "step_update",
            "step_update": {
                "conversation_id": "conv-abc-123",
                "step_index": 4,
                "state": "DONE",
                "step_type": "tool",
                "tool_name": "call_mcp_tool",
                "duration_seconds": 0.762,
                "usage": {
                    "input_tokens": 1200,
                    "output_tokens": 150,
                    "thinking_tokens": 45,
                    "cache_read_tokens": 800,
                    "total_tokens": 1350,
                },
                "tool_info": {
                    "name": "call_mcp_tool",
                    "parameters": {
                        "ServerName": "agy-translate",
                        "ToolName": "save_translated_section",
                        "Arguments": {
                            "job_id": "job_1",
                            "section_id": "sec_02",
                            "translations": [{"chunk_id": "c1"}, {"chunk_id": "c2"}],
                        },
                    },
                    "output": json.dumps({"saved": True, "chunks": 2}),
                },
            },
        }
    )
    ev = parse_ndjson_line(line)
    assert ev is not None
    assert ev.event_type == "step_update"
    assert ev.conversation_id == "conv-abc-123"
    assert ev.step_index == 4
    assert ev.tool_name == "agy-translate/save_translated_section"
    assert ev.step == "agy-translate/save_translated_section:DONE"
    assert ev.tool_summary == "agy-translate/save_translated_section (sec_02, 2 chunks) -> saved"
    assert ev.duration_seconds == 0.762
    assert ev.usage == {
        "input_tokens": 1200,
        "output_tokens": 150,
        "thinking_tokens": 45,
        "cache_read_tokens": 800,
        "total_tokens": 1350,
    }


def test_agy_runner_streams_stderr_and_supports_cancellation(tmp_path: Path) -> None:
    fake_agy = tmp_path / "fake_agy_cancel.py"
    fake_agy.write_text(
        "\n".join(
            [
                "import json, sys, time",
                "if '--version' in sys.argv:",
                "    print('1.5.29')",
                "    sys.exit(0)",
                "print(json.dumps({'event': 'init', 'conversation_id': 'c_live'}), flush=True)",
                "print('diagnostic warning on stderr', file=sys.stderr, flush=True)",
                "time.sleep(10)",
            ]
        ),
        encoding="utf-8",
    )
    wrapper = tmp_path / "fake-agy-cancel"
    wrapper.write_text(f'#!/bin/sh\nexec {sys.executable} {fake_agy} "$@"\n', encoding="utf-8")
    wrapper.chmod(0o755)

    runner = AgyRunner(agy_binary=str(wrapper))
    assert runner.get_agy_version() == "1.5.29"

    async def _run_and_cancel() -> tuple[list[StreamEvent], str]:
        cancel_ev = asyncio.Event()
        seen: list[StreamEvent] = []

        async def _on_event(ev: StreamEvent) -> None:
            seen.append(ev)
            if ev.event_type == "stderr":
                cancel_ev.set()

        result = await runner.run_async(
            "Translate paper",
            on_event=_on_event,
            cancel_event=cancel_ev,
        )
        return seen, result.status

    seen, outcome = asyncio.run(_run_and_cancel())
    assert outcome == "cancelled"
    assert any(
        ev.event_type == "stderr" and "diagnostic warning" in (ev.message or "") for ev in seen
    )


def test_parse_agy_models_output_groups_and_sorts_efforts() -> None:
    raw = (
        "\r⠋ Fetching available models...\r⠼ Fetching available models...\r"
        "gemini-4-neon-high             Gemini 4 Neon (High)\n"
        "gemini-4-neon-xhigh            Gemini 4 Neon (XHigh)\n"
        "gemini-4-neon-medium           Gemini 4 Neon (Medium)\n"
        "gemini-4-neon-low              Gemini 4 Neon (Low)\n"
        "gemini-4-carbon-high           Gemini 4 Carbon (High)\n"
        "gemini-4-carbon-low            Gemini 4 Carbon (Low)\n"
        "gemini-pro-orchestrator-neon   Orchestrator (Neon)\n"
        "claude-opus-5-5-low            Claude Opus 5.5 (Low)\n"
        "claude-opus-5-5-high           Claude Opus 5.5 (High)\n"
    )
    families = parse_agy_models_output(raw)
    assert [f.id for f in families] == [
        "gemini-4-neon",
        "gemini-4-carbon",
        "gemini-pro-orchestrator-neon",
        "claude-opus-5-5",
    ]

    neon = families[0]
    assert neon.name == "Gemini 4 Neon"
    assert [e.effort for e in neon.efforts] == ["low", "medium", "high", "xhigh"]
    assert neon.default_model_id == "gemini-4-neon-medium"

    carbon = families[1]
    assert [e.effort for e in carbon.efforts] == ["low", "high"]
    assert carbon.default_model_id == "gemini-4-carbon-high"

    orch = families[2]
    assert orch.name == "Orchestrator (Neon)"
    assert orch.efforts == []
    assert orch.default_model_id == "gemini-pro-orchestrator-neon"

    # Non-TTY piped output uses a single tab between model ID and display name
    piped_raw = (
        "gemini-4-neon-high\tGemini 4 Neon (High)\n"
        "gemini-4-neon-low\tGemini 4 Neon (Low)\n"
        "gemini-pro-orchestrator-neon\tOrchestrator (Neon)\n"
    )
    piped_families = parse_agy_models_output(piped_raw)
    assert [f.id for f in piped_families] == ["gemini-4-neon", "gemini-pro-orchestrator-neon"]
    assert [e.effort for e in piped_families[0].efforts] == ["low", "high"]


def test_parse_agy_usage_json_parses_groups_and_buckets() -> None:
    sample = json.dumps(
        {
            "status": "SUCCESS",
            "command": {
                "name": "usage",
                "data": {
                    "description": "Quota summary",
                    "groups": [
                        {
                            "name": "Gemini Models",
                            "description": "Models within this group: Gemini 4 Neon",
                            "buckets": [
                                {
                                    "id": "gemini-weekly",
                                    "name": "Weekly Limit Remaining",
                                    "window": "weekly",
                                    "remaining_fraction": 0.3368,
                                    "reset_time": "2026-12-17T10:26:32Z",
                                },
                                {
                                    "id": "gemini-5h",
                                    "name": "Five Hour Limit Remaining",
                                    "window": "5h",
                                    "remaining_fraction": 0.5384,
                                    "reset_time": "2026-12-12T19:25:19Z",
                                },
                            ],
                        }
                    ],
                },
            },
        }
    )
    groups, desc = parse_agy_usage_json(sample)
    assert desc == "Quota summary"
    assert len(groups) == 1
    assert groups[0].name == "Gemini Models"
    assert [(b.window, b.remaining_percent) for b in groups[0].buckets] == [
        ("weekly", 34),
        ("5h", 54),
    ]
