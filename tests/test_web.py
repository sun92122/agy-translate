"""Tests for the FastAPI Web UI backend, SSE streaming, and PDF serving."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from agy_translate.agy_runner import (
    AgyModelEffortOption,
    AgyModelFamily,
    AgyQuotaBucket,
    AgyQuotaGroup,
    AgyRunResult,
    StreamEvent,
)
from agy_translate.config import AppConfig
from agy_translate.mcp_server.tools import TranslationService
from agy_translate.models import ChunkTranslationItem
from agy_translate.web.app import create_app
from tests.conftest import make_single_column_english_pdf


class FakeWebRunner:
    """Mock async AgyRunner for FastAPI background execution tests."""

    def __init__(self, service: TranslationService) -> None:
        self.service = service

    def is_agy_available(self) -> bool:
        return True

    def get_agy_version(self) -> str | None:
        return "1.5.29"

    def is_mcp_registered(self) -> bool:
        return True

    def list_models(self) -> list[AgyModelFamily]:
        return [
            AgyModelFamily(
                id="gemini-4-neon",
                name="Gemini 4 Neon",
                default_model_id="gemini-4-neon-medium",
                efforts=[
                    AgyModelEffortOption(effort="low", label="Low", model_id="gemini-4-neon-low"),
                    AgyModelEffortOption(
                        effort="medium", label="Medium", model_id="gemini-4-neon-medium"
                    ),
                ],
            )
        ]

    def get_usage(self) -> tuple[list[AgyQuotaGroup], str | None]:
        return (
            [
                AgyQuotaGroup(
                    name="Gemini Models",
                    buckets=[
                        AgyQuotaBucket(
                            id="gemini-5h",
                            name="Five Hour Limit Remaining",
                            window="5h",
                            remaining_fraction=0.54,
                            remaining_percent=54,
                        )
                    ],
                )
            ],
            "Quota summary",
        )

    async def run_async(
        self,
        prompt: str,
        on_event=None,
        model=None,
        effort=None,
        cwd=None,
        cancel_event=None,
    ):
        if on_event is not None:
            await on_event(
                StreamEvent(
                    event_type="init",
                    conversation_id="conv-web-123",
                    raw={"event": "init", "conversation_id": "conv-web-123"},
                )
            )
            await on_event(
                StreamEvent(
                    event_type="step_update",
                    step_index=1,
                    step_type="tool",
                    state="DONE",
                    tool_name="agy-translate/extract_ir_and_outline",
                    tool_summary="agy-translate/extract_ir_and_outline -> 2 sections",
                    duration_seconds=0.42,
                    step="extract_ir_and_outline",
                    raw={
                        "step_update": {
                            "tool_info": {
                                "parameters": {"Arguments": {"job_id": "j1"}},
                                "output": '{"sections": 2}',
                            }
                        }
                    },
                )
            )

        # Complete the latest inspected job deterministically via TranslationService.
        jobs = self.service.repo.list_jobs(limit=1)
        job = jobs[0]
        outline = self.service.extract_ir_and_outline(job.job_id)
        for sec in outline.sections:
            if sec.status == "PENDING":
                chks = self.service.get_section_chunks(job.job_id, sec.section_id)
                self.service.save_translated_section(
                    job_id=job.job_id,
                    section_id=sec.section_id,
                    translations=[
                        ChunkTranslationItem(
                            chunk_id=c.chunk_id,
                            action="translate",
                            translated_text=f"網頁測試翻譯 {' '.join(c.placeholders)}".strip(),
                        )
                        for c in chks.chunks
                    ],
                    glossary_updates={"Sparse Attention": "稀疏注意力"},
                )
        self.service.render_translated_pdf(job_id=job.job_id, output_mode="bilingual")
        result_ev = StreamEvent(
            event_type="result",
            duration_seconds=1.25,
            usage={
                "input_tokens": 500,
                "output_tokens": 120,
                "thinking_tokens": 30,
                "cache_read_tokens": 200,
                "total_tokens": 620,
            },
            message="Done",
            raw={"status": "SUCCESS"},
        )
        if on_event is not None:
            await on_event(result_ev)
        return AgyRunResult(
            exit_code=0,
            status="completed",
            events=[result_ev],
        )


def test_web_api_upload_sse_and_pdf_serving(tmp_config: AppConfig, tmp_path: Path) -> None:
    pdf_path = make_single_column_english_pdf(tmp_path / "web_paper.pdf")
    service = TranslationService(tmp_config)
    app = create_app(
        config=tmp_config,
        runner_factory=lambda: FakeWebRunner(service),  # type: ignore[return-value]
    )

    with TestClient(app) as client:
        home = client.get("/")
        assert home.status_code == 200
        assert "agy-translate" in home.text
        assert "/static/i18n.js" in home.text

        i18n_js = client.get("/static/i18n.js")
        assert i18n_js.status_code == 200
        assert "detectBrowserLocale" in i18n_js.text

        health = client.get("/api/health")
        assert health.status_code == 200
        health_json = health.json()
        assert health_json["agy_available"] is True
        assert health_json["agy_version"] == "1.5.29"
        assert health_json["mcp_registered"] is True
        assert health_json["active_jobs"] == 0
        assert health_json["platform"] in {"macos", "windows", "linux"}
        assert health_json["frozen"] is False
        assert "agy-translate-mcp" in health_json["mcp_command"]

        info_res = client.get("/api/agy/info")
        assert info_res.status_code == 200
        info_json = info_res.json()
        assert info_json["agy_available"] is True
        assert info_json["models"][0]["id"] == "gemini-4-neon"
        assert info_json["quota_groups"][0]["buckets"][0]["remaining_percent"] == 54

        info_refresh = client.get("/api/agy/info?refresh=true")
        assert info_refresh.status_code == 200
        assert info_refresh.json()["quota_description"] == "Quota summary"

        with pdf_path.open("rb") as f:
            upload = client.post(
                "/api/jobs",
                files={"file": ("web_paper.pdf", f, "application/pdf")},
                data={
                    "target_lang": "zh-TW",
                    "output_mode": "bilingual",
                    "model": "gemini-2.5-pro",
                    "effort": "high",
                    "auto_start": "true",
                },
            )
        assert upload.status_code == 200
        payload = upload.json()
        job_id = payload["inspection"]["job_id"]
        assert payload["started"] is True

        detail_res = client.get(f"/api/jobs/{job_id}")
        assert detail_res.status_code == 200
        detail_json = detail_res.json()
        assert detail_json["job"]["status"] == "COMPLETED"
        assert detail_json["job"]["telemetry"]["model"] == "gemini-2.5-pro"
        assert detail_json["job"]["telemetry"]["total_tokens"] == 620

        # Logs JSON and .jsonl download endpoints
        logs_res = client.get(f"/api/jobs/{job_id}/logs")
        assert logs_res.status_code == 200
        logs_list = logs_res.json()["logs"]
        assert len(logs_list) >= 3
        assert any(
            entry["tool_name"] == "agy-translate/extract_ir_and_outline" for entry in logs_list
        )

        logs_dl = client.get(f"/api/jobs/{job_id}/logs?download=true")
        assert logs_dl.status_code == 200
        assert "attachment" in logs_dl.headers.get("content-disposition", "")

        # Section chunk detail inspection
        first_sec_id = detail_json["sections"][0]["section_id"]
        sec_res = client.get(f"/api/jobs/{job_id}/sections/{first_sec_id}")
        assert sec_res.status_code == 200
        sec_payload = sec_res.json()
        assert len(sec_payload["chunks"]) >= 1
        assert "網頁測試翻譯" in (sec_payload["chunks"][0]["translated_text"] or "")

        # SSE stream on terminal job must emit progress, logs_snapshot, and done and close cleanly.
        with client.stream("GET", f"/api/jobs/{job_id}/events") as sse:
            assert sse.status_code == 200
            body = "".join(sse.iter_text())
            assert "event: progress" in body
            assert "event: logs_snapshot" in body
            assert "event: done" in body

        orig_pdf = client.get(f"/api/jobs/{job_id}/pdf/original")
        assert orig_pdf.status_code == 200
        assert orig_pdf.headers["content-type"] == "application/pdf"
        assert orig_pdf.headers["content-disposition"].startswith("inline")

        bi_pdf = client.get(f"/api/jobs/{job_id}/pdf/bilingual")
        assert bi_pdf.status_code == 200
        assert bi_pdf.headers["content-type"] == "application/pdf"
        assert bi_pdf.headers["content-disposition"].startswith("inline")

        bi_download = client.get(f"/api/jobs/{job_id}/pdf/bilingual?download=true")
        assert bi_download.status_code == 200
        assert bi_download.headers["content-disposition"].startswith("attachment")

        orig_meta = client.get(f"/api/jobs/{job_id}/pdf/original/meta")
        assert orig_meta.status_code == 200
        meta_json = orig_meta.json()
        assert meta_json["page_count"] >= 1
        assert meta_json["filename"] == "web_paper.pdf"
        assert len(meta_json["page_aspect_ratios"]) == meta_json["page_count"]

        page_png = client.get(f"/api/jobs/{job_id}/pdf/original/page/1?scale=1.2")
        assert page_png.status_code == 200
        assert page_png.headers["content-type"] == "image/png"
        assert page_png.content.startswith(b"\x89PNG")

        bad_page = client.get(f"/api/jobs/{job_id}/pdf/original/page/999")
        assert bad_page.status_code == 404

        missing_mono = client.get(f"/api/jobs/{job_id}/pdf/mono")
        assert missing_mono.status_code == 404


def test_web_api_resume_and_list_jobs(tmp_config: AppConfig, tmp_path: Path) -> None:
    pdf_path = make_single_column_english_pdf(tmp_path / "resume_paper.pdf")
    service = TranslationService(tmp_config)
    app = create_app(
        config=tmp_config,
        runner_factory=lambda: FakeWebRunner(service),  # type: ignore[return-value]
    )

    with TestClient(app) as client:
        with pdf_path.open("rb") as f:
            upload = client.post(
                "/api/jobs",
                files={"file": ("resume_paper.pdf", f, "application/pdf")},
                data={"target_lang": "zh-TW", "output_mode": "bilingual", "auto_start": "false"},
            )
        assert upload.status_code == 200
        payload = upload.json()
        job_id = payload["inspection"]["job_id"]
        assert payload["started"] is False
        assert payload["detail"]["job"]["status"] == "INSPECTED"

        resumed = client.post(f"/api/jobs/{job_id}/resume")
        assert resumed.status_code == 200
        assert resumed.json()["status"] == "started"

        detail = client.get(f"/api/jobs/{job_id}")
        assert detail.status_code == 200
        assert detail.json()["job"]["status"] == "COMPLETED"

        jobs_list = client.get("/api/jobs")
        assert jobs_list.status_code == 200
        assert any(item["job"]["job_id"] == job_id for item in jobs_list.json())

        deleted = client.delete(f"/api/jobs/{job_id}")
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True
        assert client.get(f"/api/jobs/{job_id}").status_code == 404


def test_web_api_cancel_and_active_delete_guard(tmp_config: AppConfig, tmp_path: Path) -> None:
    pdf_path = make_single_column_english_pdf(tmp_path / "cancel_paper.pdf")

    class CancellableFakeRunner:
        def __init__(self) -> None:
            self.started = asyncio.Event()

        def is_agy_available(self) -> bool:
            return True

        async def run_async(
            self,
            prompt: str,
            on_event=None,
            model=None,
            effort=None,
            cwd=None,
            cancel_event=None,
        ):
            self.started.set()
            assert cancel_event is not None
            await cancel_event.wait()
            return AgyRunResult(
                exit_code=-15,
                status="cancelled",
                events=[],
                error_message="Cancelled by user",
            )

    runner = CancellableFakeRunner()
    app = create_app(config=tmp_config, runner_factory=lambda: runner)  # type: ignore[return-value]

    async def _exercise() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            with pdf_path.open("rb") as f:
                res = await client.post(
                    "/api/jobs",
                    files={"file": ("cancel_paper.pdf", f, "application/pdf")},
                    data={"target_lang": "zh-TW", "auto_start": "true"},
                )
            assert res.status_code == 200
            job_id = res.json()["inspection"]["job_id"]
            await asyncio.wait_for(runner.started.wait(), timeout=2.0)

            # Deleting an active job must return 409 Conflict.
            conflict = await client.delete(f"/api/jobs/{job_id}")
            assert conflict.status_code == 409

            # Cancelling must terminate cleanly and mark CANCELLED.
            cancel_res = await client.post(f"/api/jobs/{job_id}/cancel")
            assert cancel_res.status_code == 200
            assert cancel_res.json()["cancelled"] is True

            for _ in range(30):
                detail = await client.get(f"/api/jobs/{job_id}")
                if detail.json()["job"]["status"] == "CANCELLED":
                    break
                await asyncio.sleep(0.02)
            assert detail.json()["job"]["status"] == "CANCELLED"

            # Delete succeeds once no longer running.
            ok_del = await client.delete(f"/api/jobs/{job_id}")
            assert ok_del.status_code == 200
            assert json.loads(ok_del.text)["deleted"] is True

    asyncio.run(_exercise())
