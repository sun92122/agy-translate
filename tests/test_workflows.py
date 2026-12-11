"""Tests for Phase 3 workflows: arXiv download, batch folders, Zotero, and SDK runner."""

from __future__ import annotations

import sqlite3
import sys
import types
from pathlib import Path

import httpx
import pytest

from agy_translate.agy_runner import AgyRunResult, StreamEvent
from agy_translate.config import AppConfig
from agy_translate.mcp_server.tools import TranslationService
from agy_translate.sdk_runner import SdkRunner, get_runner_for_backend
from agy_translate.workflows.arxiv import download_arxiv_pdf, parse_arxiv_identifier
from agy_translate.workflows.batch import discover_batch_pdfs, run_batch_folder
from agy_translate.workflows.zotero import ZoteroLibrary
from tests.conftest import make_single_column_english_pdf, make_traditional_chinese_pdf


def test_parse_and_download_arxiv_pdf(tmp_path: Path) -> None:
    assert parse_arxiv_identifier("1706.03762") == "1706.03762"
    assert parse_arxiv_identifier("arXiv:2310.06825v2") == "2310.06825v2"
    assert parse_arxiv_identifier("https://arxiv.org/abs/1706.03762") == "1706.03762"
    assert parse_arxiv_identifier("https://arxiv.org/pdf/2310.06825.pdf") == "2310.06825"
    assert parse_arxiv_identifier("cs/0112017v1") == "cs/0112017v1"
    assert parse_arxiv_identifier("not-an-arxiv-id") is None

    sample_pdf = make_single_column_english_pdf(tmp_path / "src.pdf").read_bytes()

    def _handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://arxiv.org/pdf/1706.03762.pdf"
        return httpx.Response(200, content=sample_pdf)

    client = httpx.Client(transport=httpx.MockTransport(_handler))
    downloaded = download_arxiv_pdf(
        "https://arxiv.org/abs/1706.03762", tmp_path / "dl", client=client
    )
    assert downloaded.is_file()
    assert downloaded.name == "1706.03762.pdf"
    assert downloaded.read_bytes().startswith(b"%PDF-")


def test_batch_folder_discovery_skip_and_rate_limit_halt(
    tmp_config: AppConfig,
    tmp_path: Path,
) -> None:
    batch_dir = tmp_path / "papers"
    batch_dir.mkdir()
    make_traditional_chinese_pdf(batch_dir / "01_already_zh.pdf")
    make_single_column_english_pdf(batch_dir / "02_english_a.pdf")
    make_single_column_english_pdf(batch_dir / "03_english_b.pdf")
    # Generated output artifacts must be ignored during discovery.
    (batch_dir / "02_english_a.zh-TW.bilingual.pdf").write_bytes(b"%PDF-1.4")

    discovered = discover_batch_pdfs(batch_dir)
    assert [p.name for p in discovered] == [
        "01_already_zh.pdf",
        "02_english_a.pdf",
        "03_english_b.pdf",
    ]

    class _RateLimitingRunner:
        def is_agy_available(self) -> bool:
            return True

        def run(self, prompt: str, **kwargs) -> AgyRunResult:
            return AgyRunResult(
                exit_code=1,
                status="rate_limited",
                events=[],
                stderr="HTTP 429",
                error_message="Rate limit hit",
            )

        async def run_async(self, prompt: str, **kwargs) -> AgyRunResult:
            raise NotImplementedError

    service = TranslationService(tmp_config)
    summary = run_batch_folder(
        folder=batch_dir,
        service=service,
        runner=_RateLimitingRunner(),
        target_lang="zh-TW",
    )
    assert summary.total == 3
    assert summary.skipped == 1
    assert summary.failed == 1
    assert [item.outcome for item in summary.items] == ["skipped", "rate_limited", "pending"]


def test_zotero_library_query_and_sidecar(tmp_path: Path) -> None:
    zotero_dir = tmp_path / "Zotero"
    storage_dir = zotero_dir / "storage" / "ATTKEY01"
    storage_dir.mkdir(parents=True)
    pdf_path = make_single_column_english_pdf(storage_dir / "attention.pdf")

    db_path = zotero_dir / "zotero.sqlite"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE items (itemID INTEGER PRIMARY KEY, key TEXT NOT NULL);
        CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT NOT NULL);
        CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE itemData (
            itemID INTEGER NOT NULL, fieldID INTEGER NOT NULL, valueID INTEGER NOT NULL
        );
        CREATE TABLE itemAttachments (
            itemID INTEGER PRIMARY KEY,
            parentItemID INTEGER,
            contentType TEXT,
            path TEXT
        );
        CREATE TABLE collections (collectionID INTEGER PRIMARY KEY, collectionName TEXT NOT NULL);
        CREATE TABLE collectionItems (collectionID INTEGER NOT NULL, itemID INTEGER NOT NULL);
        CREATE TABLE tags (tagID INTEGER PRIMARY KEY, name TEXT NOT NULL);
        CREATE TABLE itemTags (itemID INTEGER NOT NULL, tagID INTEGER NOT NULL);

        INSERT INTO items VALUES (1, 'PARENT01'), (2, 'ATTKEY01');
        INSERT INTO fields VALUES (1, 'title');
        INSERT INTO itemDataValues VALUES (1, 'Attention Is All You Need');
        INSERT INTO itemData VALUES (1, 1, 1);
        INSERT INTO itemAttachments VALUES (2, 1, 'application/pdf', 'storage:attention.pdf');
        INSERT INTO collections VALUES (10, 'LLM-Papers');
        INSERT INTO collectionItems VALUES (10, 1);
        INSERT INTO tags VALUES (20, 'transformer');
        INSERT INTO itemTags VALUES (1, 20);
        """
    )
    conn.commit()
    conn.close()

    lib = ZoteroLibrary(zotero_dir)
    assert lib.is_available() is True
    items = lib.list_pdf_attachments(collection="LLM", tag="transformer")
    assert len(items) == 1
    assert items[0].item_key == "ATTKEY01"
    assert items[0].parent_title == "Attention Is All You Need"
    assert Path(items[0].pdf_path) == pdf_path.resolve()

    sidecar = lib.write_translation_sidecar(
        items[0],
        job_id="job_z1",
        outputs={"bilingual_pdf": "/tmp/out.pdf"},
        target_lang="zh-TW",
    )
    assert sidecar.is_file()
    assert "job_z1" in sidecar.read_text(encoding="utf-8")


def test_sdk_runner_missing_and_mocked(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = get_runner_for_backend("sdk")
    assert isinstance(runner, SdkRunner)
    assert runner.is_agy_available() is False
    with pytest.raises(RuntimeError, match="google-antigravity"):
        runner.run("Translate paper")

    class _FakeCall:
        name = "inspect_pdf"
        args = {"pdf_path": "paper.pdf"}

    class _FakeResponse:
        @property
        def tool_calls(self):
            async def _gen():
                yield _FakeCall()

            return _gen()

        def __aiter__(self):
            async def _tokens():
                yield "Translated "
                yield "OK"

            return _tokens()

    class _FakeAgent:
        def __init__(self, cfg) -> None:
            self.cfg = cfg

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args) -> None:
            return None

        async def chat(self, prompt: str):
            return _FakeResponse()

    fake_google = types.ModuleType("google")
    fake_agy = types.ModuleType("google.antigravity")
    fake_agy.Agent = _FakeAgent  # type: ignore[attr-defined]
    fake_agy.LocalAgentConfig = lambda **kw: kw  # type: ignore[attr-defined]
    fake_agy.CapabilitiesConfig = lambda **kw: kw  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "google", fake_google)
    monkeypatch.setitem(sys.modules, "google.antigravity", fake_agy)
    monkeypatch.setattr(SdkRunner, "is_sdk_installed", staticmethod(lambda: True))

    seen: list[StreamEvent] = []
    res = runner.run("Translate paper", on_event=seen.append)
    assert res.status == "completed"
    assert any(ev.step == "inspect_pdf" for ev in seen)
    assert any(ev.event_type == "result" and ev.message == "Translated OK" for ev in seen)
