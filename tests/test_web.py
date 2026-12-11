"""Tests for the FastAPI Web UI backend, SSE streaming, and PDF serving."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from agy_translate.agy_runner import AgyRunResult, StreamEvent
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

    async def run_async(self, prompt: str, on_event=None, model=None, effort=None, cwd=None):
        if on_event is not None:
            await on_event(StreamEvent(event_type="step_update", step="extract_ir_and_outline"))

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
        return AgyRunResult(
            exit_code=0,
            status="completed",
            events=[StreamEvent(event_type="result", message="Done")],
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

        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["agy_available"] is True

        with pdf_path.open("rb") as f:
            upload = client.post(
                "/api/jobs",
                files={"file": ("web_paper.pdf", f, "application/pdf")},
                data={"target_lang": "zh-TW", "output_mode": "bilingual", "auto_start": "true"},
            )
        assert upload.status_code == 200
        payload = upload.json()
        job_id = payload["inspection"]["job_id"]
        assert payload["started"] is True

        detail_res = client.get(f"/api/jobs/{job_id}")
        assert detail_res.status_code == 200
        assert detail_res.json()["job"]["status"] == "COMPLETED"

        # SSE stream on terminal job must emit progress + done and close cleanly.
        with client.stream("GET", f"/api/jobs/{job_id}/events") as sse:
            assert sse.status_code == 200
            body = "".join(sse.iter_text())
            assert "event: progress" in body
            assert "event: done" in body

        orig_pdf = client.get(f"/api/jobs/{job_id}/pdf/original")
        assert orig_pdf.status_code == 200
        assert orig_pdf.headers["content-type"] == "application/pdf"

        bi_pdf = client.get(f"/api/jobs/{job_id}/pdf/bilingual")
        assert bi_pdf.status_code == 200
        assert bi_pdf.headers["content-type"] == "application/pdf"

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
