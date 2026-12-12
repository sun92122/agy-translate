"""Typer + Rich CLI entry point for agy-translate."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from agy_translate import __version__
from agy_translate.agy_runner import (
    SCOPED_ALLOW_RULES,
    AgyRunner,
    StreamEvent,
    build_resume_prompt,
    build_translation_prompt,
)
from agy_translate.config import AppConfig
from agy_translate.mcp_server.server import main as run_mcp_server
from agy_translate.mcp_server.tools import TranslationService
from agy_translate.models import OutputMode
from agy_translate.sdk_runner import BackendType, RunnerProtocol, get_runner_for_backend
from agy_translate.workflows.arxiv import download_arxiv_pdf, parse_arxiv_identifier
from agy_translate.workflows.batch import run_batch_folder
from agy_translate.workflows.zotero import ZoteroLibrary

app = typer.Typer(
    name="agy-translate",
    help="Layout-preserving academic PDF translation powered by Google Antigravity CLI (agy).",
    no_args_is_help=True,
)
zotero_app = typer.Typer(help="Query and translate papers from a local Zotero library.")
app.add_typer(zotero_app, name="zotero")
console = Console()


def _get_service() -> TranslationService:
    return TranslationService(AppConfig())


def _get_runner(backend: BackendType = "cli") -> RunnerProtocol:
    return get_runner_for_backend(backend)


def _execute_agy_with_progress(
    *,
    runner: RunnerProtocol,
    prompt: str,
    model: str | None,
    effort: str | None,
    cwd: Path | None = None,
) -> int:
    if not runner.is_agy_available():
        console.print(
            "[red]Error:[/red] Selected runner backend is unavailable.\n"
            "Ensure `agy` CLI is installed and signed in (`agy` or `agy login`), "
            "or install optional `agy-translate[enterprise]` for `--backend sdk`."
        )
        return 1

    ensure_fn = getattr(runner, "ensure_mcp_registered", None)
    if callable(ensure_fn) and not ensure_fn():
        console.print(
            "[yellow]Warning:[/yellow] Could not auto-register `agy-translate` MCP server; "
            "run `agy-translate setup --register` if tools are missing."
        )

    with console.status(
        "[bold cyan]Running Antigravity (`agy`) translation workflow...[/bold cyan]"
    ) as status:

        def _on_event(ev: StreamEvent) -> None:
            if ev.step:
                status.update(f"[bold cyan]agy:[/bold cyan] {ev.step}")
            elif ev.message:
                short = ev.message.strip().splitlines()[0][:80]
                status.update(f"[bold cyan]agy:[/bold cyan] {short}")

        result = runner.run(prompt, on_event=_on_event, model=model, effort=effort, cwd=cwd)

    if result.status == "completed":
        console.print("[green]Translation workflow finished successfully.[/green]")
        for ev in reversed(result.events):
            if ev.event_type == "result" and ev.message:
                console.print(Panel(ev.message, title="agy summary", border_style="green"))
                break
        return 0

    console.print(f"[red]agy exited with status '{result.status}' (code {result.exit_code}).[/red]")
    if result.error_message:
        console.print(f"[dim]{result.error_message}[/dim]")
    console.print(
        "[yellow]Any completed sections are safely saved in SQLite. "
        "Run `agy-translate status` and `agy-translate --resume <job_id>` to continue.[/yellow]"
    )
    return result.exit_code or 1


@app.callback(invoke_without_command=True)
def root_callback(
    ctx: typer.Context,
    resume_job: Annotated[
        str | None,
        typer.Option("--resume", help="Resume an existing translation job by job_id."),
    ] = None,
    version: Annotated[
        bool,
        typer.Option("--version", help="Show version and exit."),
    ] = False,
) -> None:
    """Handle top-level `--resume <job_id>` and `--version` flags."""
    if version:
        console.print(f"agy-translate {__version__}")
        raise typer.Exit(0)

    if resume_job:
        _run_resume_flow(resume_job, output_dir=None, model=None, effort=None, backend="cli")
        raise typer.Exit(0)

    if ctx.invoked_subcommand is None:
        console.print(ctx.get_help())
        raise typer.Exit(0)


@app.command()
def inspect(
    pdf_path: Annotated[Path, typer.Argument(help="Path to the PDF file to inspect.")],
    target_lang: Annotated[
        str, typer.Option("--target-lang", "-t", help="Target language code.")
    ] = "zh-TW",
    force: Annotated[
        bool,
        typer.Option("--force", help="Force translation even if already in target language."),
    ] = False,
    translate_references: Annotated[
        bool, typer.Option("--translate-references", help="Include References section.")
    ] = False,
    translate_tables: Annotated[
        bool,
        typer.Option("--translate-tables/--no-translate-tables", help="Translate table cells."),
    ] = True,
    translate_captions: Annotated[
        bool,
        typer.Option(
            "--translate-captions/--no-translate-captions",
            help="Translate figure/table captions.",
        ),
    ] = True,
    pages: Annotated[
        str | None,
        typer.Option("--pages", help="Optional 1-based page filter (e.g. '1-3,5')."),
    ] = None,
) -> None:
    """Run deterministic pre-flight inspection (scanned check & Tier-1 language check)."""
    service = _get_service()
    try:
        res = service.inspect_pdf(
            pdf_path=str(pdf_path),
            target_lang=target_lang,
            force_translate=force,
            translate_references=translate_references,
            translate_tables=translate_tables,
            translate_captions=translate_captions,
            pages=pages,
        )
    except FileNotFoundError as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1) from exc

    table = Table(title=f"Pre-flight Inspection: {pdf_path.name}")
    table.add_column("Field", style="cyan")
    table.add_column("Value")
    table.add_row("job_id", res.job_id)
    table.add_row("page_count", str(res.page_count))
    table.add_row("is_scanned", str(res.is_scanned))
    table.add_row("recommended_engine", res.recommended_engine)
    table.add_row("detected_primary_lang", str(res.detected_primary_lang))
    table.add_row("target_lang_ratio", f"{res.target_lang_ratio:.2%}")
    table.add_row("needs_translation", str(res.needs_translation))
    if pages:
        table.add_row("pages", pages)
    if res.skip_reason:
        table.add_row("skip_reason", res.skip_reason)
    console.print(table)

    for warning in res.warnings:
        console.print(f"[yellow]Warning:[/yellow] {warning}")


def _resolve_pdf_or_arxiv(source: str, config: AppConfig) -> Path:
    arxiv_id = parse_arxiv_identifier(source)
    if arxiv_id is not None:
        download_dir = config.state_dir / "downloads"
        console.print(f"Downloading arXiv paper [bold]{arxiv_id}[/bold]...")
        return download_arxiv_pdf(arxiv_id, download_dir)
    return Path(source)


@app.command()
def translate(
    source: Annotated[
        str,
        typer.Argument(help="Local PDF path or arXiv ID/URL (e.g. 1706.03762)."),
    ],
    target_lang: Annotated[
        str, typer.Option("--target-lang", "-t", help="Target language code.")
    ] = "zh-TW",
    output_mode: Annotated[
        OutputMode,
        typer.Option("--output-mode", "-m", help="Output mode: mono, bilingual, or both."),
    ] = "bilingual",
    output_dir: Annotated[
        Path | None, typer.Option("--output-dir", "-o", help="Directory for output PDFs.")
    ] = None,
    force: Annotated[
        bool,
        typer.Option("--force", help="Translate even if paper is already in target language."),
    ] = False,
    translate_references: Annotated[
        bool, typer.Option("--translate-references", help="Also translate References section.")
    ] = False,
    translate_tables: Annotated[
        bool,
        typer.Option("--translate-tables/--no-translate-tables", help="Translate table cells."),
    ] = True,
    translate_captions: Annotated[
        bool,
        typer.Option(
            "--translate-captions/--no-translate-captions",
            help="Translate figure/table captions.",
        ),
    ] = True,
    pages: Annotated[
        str | None,
        typer.Option("--pages", help="Optional 1-based page filter (e.g. '1-3,5')."),
    ] = None,
    model: Annotated[
        str | None, typer.Option("--model", help="Optional Gemini model passed to `agy`.")
    ] = None,
    effort: Annotated[
        str | None, typer.Option("--effort", help="Optional reasoning effort passed to `agy`.")
    ] = None,
    backend: Annotated[
        BackendType,
        typer.Option("--backend", help="Agent runtime backend: cli (default) or sdk."),
    ] = "cli",
) -> None:
    """Translate an academic PDF or arXiv paper via unmodified `agy` or enterprise SDK."""
    cfg = AppConfig()
    try:
        pdf_path = _resolve_pdf_or_arxiv(source, cfg)
    except Exception as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1) from exc

    if not pdf_path.is_file():
        console.print(f"[red]Error:[/red] PDF file not found: {pdf_path}")
        raise typer.Exit(1)

    runner = _get_runner() if backend == "cli" else _get_runner(backend)
    prompt = build_translation_prompt(
        pdf_path=pdf_path,
        target_lang=target_lang,
        output_mode=output_mode,
        output_dir=output_dir,
        force_translate=force,
        translate_references=translate_references,
        translate_tables=translate_tables,
        translate_captions=translate_captions,
        pages=pages,
    )
    code = _execute_agy_with_progress(
        runner=runner,
        prompt=prompt,
        model=model,
        effort=effort,
        cwd=Path.cwd(),
    )
    if code != 0:
        raise typer.Exit(code)


@app.command()
def arxiv(
    identifier: Annotated[
        str,
        typer.Argument(
            help="arXiv identifier or URL (e.g. 1706.03762 or https://arxiv.org/abs/1706.03762)."
        ),
    ],
    target_lang: Annotated[
        str, typer.Option("--target-lang", "-t", help="Target language code.")
    ] = "zh-TW",
    output_mode: Annotated[
        OutputMode,
        typer.Option("--output-mode", "-m", help="Output mode: mono, bilingual, or both."),
    ] = "bilingual",
    output_dir: Annotated[
        Path | None, typer.Option("--output-dir", "-o", help="Directory for output PDFs.")
    ] = None,
    force: Annotated[
        bool,
        typer.Option("--force", help="Translate even if paper is already in target language."),
    ] = False,
    translate_references: Annotated[
        bool, typer.Option("--translate-references", help="Also translate References section.")
    ] = False,
    translate_tables: Annotated[
        bool,
        typer.Option("--translate-tables/--no-translate-tables", help="Translate table cells."),
    ] = True,
    translate_captions: Annotated[
        bool,
        typer.Option(
            "--translate-captions/--no-translate-captions",
            help="Translate figure/table captions.",
        ),
    ] = True,
    pages: Annotated[
        str | None,
        typer.Option("--pages", help="Optional 1-based page filter (e.g. '1-3,5')."),
    ] = None,
    model: Annotated[
        str | None, typer.Option("--model", help="Optional Gemini model passed to `agy`.")
    ] = None,
    effort: Annotated[
        str | None, typer.Option("--effort", help="Optional reasoning effort passed to `agy`.")
    ] = None,
    backend: Annotated[
        BackendType,
        typer.Option("--backend", help="Agent runtime backend: cli (default) or sdk."),
    ] = "cli",
) -> None:
    """Download an arXiv paper PDF directly and translate it."""
    if parse_arxiv_identifier(identifier) is None:
        console.print(f"[red]Error:[/red] Invalid arXiv identifier or URL: {identifier}")
        raise typer.Exit(1)
    translate(
        source=identifier,
        target_lang=target_lang,
        output_mode=output_mode,
        output_dir=output_dir,
        force=force,
        translate_references=translate_references,
        translate_tables=translate_tables,
        translate_captions=translate_captions,
        pages=pages,
        model=model,
        effort=effort,
        backend=backend,
    )


@app.command()
def batch(
    folder: Annotated[Path, typer.Argument(help="Directory containing academic PDFs.")],
    target_lang: Annotated[
        str, typer.Option("--target-lang", "-t", help="Target language code.")
    ] = "zh-TW",
    output_mode: Annotated[
        OutputMode,
        typer.Option("--output-mode", "-m", help="Output mode: mono, bilingual, or both."),
    ] = "bilingual",
    output_dir: Annotated[
        Path | None, typer.Option("--output-dir", "-o", help="Shared output directory.")
    ] = None,
    recursive: Annotated[
        bool, typer.Option("--recursive", "-r", help="Recursively discover PDFs.")
    ] = False,
    force: Annotated[
        bool,
        typer.Option("--force", help="Translate even if papers are already in target language."),
    ] = False,
    translate_references: Annotated[
        bool, typer.Option("--translate-references", help="Also translate References section.")
    ] = False,
    translate_tables: Annotated[
        bool,
        typer.Option("--translate-tables/--no-translate-tables", help="Translate table cells."),
    ] = True,
    translate_captions: Annotated[
        bool,
        typer.Option(
            "--translate-captions/--no-translate-captions",
            help="Translate figure/table captions.",
        ),
    ] = True,
    pages: Annotated[
        str | None,
        typer.Option("--pages", help="Optional 1-based page filter (e.g. '1-3,5')."),
    ] = None,
    continue_on_error: Annotated[
        bool,
        typer.Option("--continue-on-error", help="Continue remaining PDFs on non-quota failures."),
    ] = False,
    model: Annotated[
        str | None, typer.Option("--model", help="Optional Gemini model passed to `agy`.")
    ] = None,
    effort: Annotated[
        str | None, typer.Option("--effort", help="Optional reasoning effort passed to `agy`.")
    ] = None,
    backend: Annotated[
        BackendType,
        typer.Option("--backend", help="Agent runtime backend: cli (default) or sdk."),
    ] = "cli",
) -> None:
    """Translate all PDFs in a folder sequentially with pre-flight skip & quota halt."""
    if not folder.is_dir():
        console.print(f"[red]Error:[/red] Folder not found: {folder}")
        raise typer.Exit(1)

    service = _get_service()
    runner = _get_runner() if backend == "cli" else _get_runner(backend)
    if not runner.is_agy_available():
        console.print("[red]Error:[/red] Selected runner backend is unavailable.")
        raise typer.Exit(1)

    ensure_fn = getattr(runner, "ensure_mcp_registered", None)
    if callable(ensure_fn):
        ensure_fn()

    summary = run_batch_folder(
        folder=folder,
        service=service,
        runner=runner,
        target_lang=target_lang,
        output_mode=output_mode,
        output_dir=output_dir,
        recursive=recursive,
        force_translate=force,
        translate_references=translate_references,
        translate_tables=translate_tables,
        translate_captions=translate_captions,
        pages=pages,
        continue_on_error=continue_on_error,
        model=model,
        effort=effort,
    )

    table = Table(title=f"Batch Summary ({summary.total} PDFs)")
    table.add_column("PDF", style="cyan")
    table.add_column("Job ID")
    table.add_column("Outcome")
    table.add_column("Reason")
    for item in summary.items:
        table.add_row(
            Path(item.pdf_path).name,
            item.job_id or "-",
            item.outcome,
            item.reason or "-",
        )
    console.print(table)
    if summary.failed > 0:
        raise typer.Exit(1)


@zotero_app.command("list")
def zotero_list(
    query: Annotated[str | None, typer.Option("--query", "-q", help="Filter by title/key.")] = None,
    collection: Annotated[
        str | None, typer.Option("--collection", "-c", help="Filter by collection name.")
    ] = None,
    tag: Annotated[str | None, typer.Option("--tag", help="Filter by tag name.")] = None,
    limit: Annotated[int, typer.Option("--limit", help="Max attachments to display.")] = 30,
    zotero_dir: Annotated[
        Path | None, typer.Option("--zotero-dir", help="Override Zotero data directory.")
    ] = None,
) -> None:
    """List local Zotero PDF attachments matching optional filters."""
    lib = ZoteroLibrary(zotero_dir)
    try:
        items = lib.list_pdf_attachments(query=query, collection=collection, tag=tag, limit=limit)
    except FileNotFoundError as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1) from exc

    if not items:
        console.print("No matching Zotero PDF attachments found.")
        return

    table = Table(title=f"Zotero PDF Attachments ({len(items)})")
    table.add_column("Key", style="cyan")
    table.add_column("Title")
    table.add_column("File")
    table.add_column("Collections")
    for att in items:
        table.add_row(
            att.item_key,
            att.parent_title[:55],
            att.filename,
            ", ".join(att.collections) or "-",
        )
    console.print(table)


@zotero_app.command("translate")
def zotero_translate(
    key: Annotated[str | None, typer.Option("--key", "-k", help="Zotero item key.")] = None,
    query: Annotated[str | None, typer.Option("--query", "-q", help="Filter by title.")] = None,
    collection: Annotated[
        str | None, typer.Option("--collection", "-c", help="Filter by collection.")
    ] = None,
    tag: Annotated[str | None, typer.Option("--tag", help="Filter by tag.")] = None,
    target_lang: Annotated[
        str, typer.Option("--target-lang", "-t", help="Target language code.")
    ] = "zh-TW",
    output_mode: Annotated[
        OutputMode,
        typer.Option("--output-mode", "-m", help="Output mode: mono, bilingual, or both."),
    ] = "bilingual",
    output_dir: Annotated[
        Path | None, typer.Option("--output-dir", "-o", help="Override output directory.")
    ] = None,
    pages: Annotated[
        str | None,
        typer.Option("--pages", help="Optional 1-based page filter (e.g. '1-3,5')."),
    ] = None,
    zotero_dir: Annotated[
        Path | None, typer.Option("--zotero-dir", help="Override Zotero data directory.")
    ] = None,
    model: Annotated[str | None, typer.Option("--model", help="Optional model.")] = None,
    effort: Annotated[str | None, typer.Option("--effort", help="Optional effort.")] = None,
    backend: Annotated[BackendType, typer.Option("--backend", help="cli or sdk.")] = "cli",
) -> None:
    """Translate the first matching Zotero PDF attachment and write sidecar metadata."""
    lib = ZoteroLibrary(zotero_dir)
    try:
        items = lib.list_pdf_attachments(
            query=key or query,
            collection=collection,
            tag=tag,
            limit=20,
        )
    except FileNotFoundError as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1) from exc

    if key:
        items = [it for it in items if it.item_key.lower() == key.lower()]
    if not items:
        console.print("[red]Error:[/red] No matching Zotero PDF attachment found.")
        raise typer.Exit(1)

    att = items[0]
    pdf_path = Path(att.pdf_path)
    effective_out_dir = output_dir or (pdf_path.parent / "translated")
    service = _get_service()
    insp = service.inspect_pdf(
        pdf_path=str(pdf_path),
        target_lang=target_lang,
        output_mode=output_mode,
        pages=pages,
    )
    if not insp.needs_translation:
        console.print(f"[yellow]Skipped:[/yellow] {insp.skip_reason}")
        return

    runner = _get_runner() if backend == "cli" else _get_runner(backend)
    prompt = build_translation_prompt(
        pdf_path=pdf_path,
        target_lang=target_lang,
        output_mode=output_mode,
        output_dir=effective_out_dir,
        pages=pages,
        job_id=insp.job_id,
    )
    code = _execute_agy_with_progress(
        runner=runner,
        prompt=prompt,
        model=model,
        effort=effort,
        cwd=Path.cwd(),
    )
    if code != 0:
        raise typer.Exit(code)

    job = service.repo.get_job(insp.job_id)
    if job is not None and job.outputs:
        sidecar = lib.write_translation_sidecar(
            att,
            job_id=insp.job_id,
            outputs=job.outputs,
            target_lang=target_lang,
        )
        console.print(f"Wrote Zotero sidecar: {sidecar}")


def _run_resume_flow(
    job_id: str,
    *,
    output_dir: Path | None,
    model: str | None,
    effort: str | None,
    backend: BackendType = "cli",
) -> None:
    service = _get_service()
    detail = service.repo.get_job_detail(job_id)
    if detail is None:
        console.print(f"[red]Error:[/red] Unknown job_id: {job_id}")
        raise typer.Exit(1)

    pending = service.repo.get_pending_section_ids(job_id)
    console.print(
        f"Resuming [bold]{job_id}[/bold] ({Path(detail.job.source_pdf_path).name}) — "
        f"{len(pending)} pending section(s)."
    )
    runner = _get_runner() if backend == "cli" else _get_runner(backend)
    prompt = build_resume_prompt(
        job_id=job_id,
        output_mode=detail.job.output_mode,
        output_dir=output_dir,
    )
    code = _execute_agy_with_progress(
        runner=runner,
        prompt=prompt,
        model=model,
        effort=effort,
        cwd=Path.cwd(),
    )
    if code != 0:
        raise typer.Exit(code)


@app.command()
def resume(
    job_id: Annotated[str, typer.Argument(help="Job ID to resume.")],
    output_dir: Annotated[
        Path | None, typer.Option("--output-dir", "-o", help="Override output directory.")
    ] = None,
    model: Annotated[
        str | None, typer.Option("--model", help="Optional model passed to `agy`.")
    ] = None,
    effort: Annotated[
        str | None, typer.Option("--effort", help="Optional effort passed to `agy`.")
    ] = None,
    backend: Annotated[
        BackendType,
        typer.Option("--backend", help="Agent runtime backend: cli (default) or sdk."),
    ] = "cli",
) -> None:
    """Resume an interrupted or rate-limited translation job."""
    _run_resume_flow(job_id, output_dir=output_dir, model=model, effort=effort, backend=backend)


@app.command()
def status(
    job_id: Annotated[
        str | None, typer.Argument(help="Optional job_id for detailed section breakdown.")
    ] = None,
) -> None:
    """Inspect persisted translation jobs and section progress."""
    service = _get_service()
    if job_id is None:
        jobs = service.repo.list_jobs(limit=25)
        if not jobs:
            console.print("No translation jobs recorded yet.")
            return
        table = Table(title="Recent agy-translate Jobs")
        table.add_column("Job ID", style="cyan")
        table.add_column("PDF")
        table.add_column("Lang")
        table.add_column("Mode")
        table.add_column("Status")
        table.add_column("Pages", justify="right")
        for j in jobs:
            table.add_row(
                j.job_id,
                Path(j.source_pdf_path).name,
                j.target_lang,
                j.output_mode,
                j.status,
                str(j.page_count),
            )
        console.print(table)
        return

    detail = service.repo.get_job_detail(job_id)
    if detail is None:
        console.print(f"[red]Error:[/red] Unknown job_id: {job_id}")
        raise typer.Exit(1)

    j = detail.job
    console.print(
        Panel(
            f"Source: {j.source_pdf_path}\n"
            f"Status: {j.status} | Target: {j.target_lang} | Mode: {j.output_mode}\n"
            f"Chunks: {detail.completed_chunks}/{detail.total_chunks} "
            f"| Glossary terms: {len(detail.glossary)}",
            title=f"Job {j.job_id}",
            border_style="cyan",
        )
    )
    if detail.sections:
        sec_table = Table(title="Sections")
        sec_table.add_column("ID", style="cyan")
        sec_table.add_column("Title")
        sec_table.add_column("Lang")
        sec_table.add_column("Status")
        sec_table.add_column("Chunks", justify="right")
        sec_table.add_column("Skip Reason")
        for s in detail.sections:
            sec_table.add_row(
                s.section_id,
                s.title,
                s.detected_lang or "-",
                s.status,
                str(s.chunk_count),
                s.skip_reason or "-",
            )
        console.print(sec_table)


@app.command()
def web(
    host: Annotated[
        str, typer.Option("--host", help="Bind host for the local Web UI.")
    ] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", help="Port for the local Web UI.")] = 8765,
    open_browser: Annotated[
        bool,
        typer.Option(
            "--open/--no-open", help="Open the Web UI in your default browser on startup."
        ),
    ] = False,
    shortcuts: Annotated[
        bool,
        typer.Option(
            "--shortcuts/--no-shortcuts",
            help="Enable interactive single-key terminal shortcuts when running in a TTY.",
        ),
    ] = True,
) -> None:
    """Launch the local FastAPI Web UI with interactive terminal shortcuts."""
    import threading
    import webbrowser

    import uvicorn

    from agy_translate.web.app import create_app
    from agy_translate.web.terminal import (
        KeyboardShortcutLoop,
        WebConsoleController,
        resolve_browser_url,
    )

    fastapi_app = create_app()
    uvicorn_config = uvicorn.Config(fastapi_app, host=host, port=port, log_level="info")
    server = uvicorn.Server(uvicorn_config)

    controller = WebConsoleController(
        host=host,
        port=port,
        console=console,
        on_quit=lambda: setattr(server, "should_exit", True),
        get_active_jobs=lambda: int(fastapi_app.state.event_bus.active_jobs()),
        get_recent_jobs=lambda: list(fastapi_app.state.translation_service.repo.list_jobs(limit=5)),
    )
    shortcut_loop = KeyboardShortcutLoop(controller)
    interactive = shortcuts and shortcut_loop.is_interactive()
    controller.print_banner(shortcuts_enabled=interactive)

    if open_browser:
        url = resolve_browser_url(host, port)
        timer = threading.Timer(0.6, webbrowser.open, args=(url,))
        timer.daemon = True
        timer.start()

    if interactive:
        shortcut_loop.start()

    try:
        server.run()
    finally:
        shortcut_loop.stop()


@app.command()
def mcp() -> None:
    """Start the local agy-translate MCP stdio server."""
    run_mcp_server()


@app.command()
def setup(
    register: Annotated[
        bool,
        typer.Option("--register", help="Automatically register agy-translate via `agy mcp add`."),
    ] = False,
) -> None:
    """Check `agy` installation, optionally register MCP server, and print scoped permissions."""
    runner = _get_runner()
    agy_ok = runner.is_agy_available()
    status_line = "[green]Found on PATH[/green]" if agy_ok else "[yellow]Not found on PATH[/yellow]"
    console.print(f"Antigravity CLI (`agy`): {status_line}")

    mcp_cmd_parts = AgyRunner.default_mcp_command()
    mcp_command = mcp_cmd_parts[0]
    mcp_args = mcp_cmd_parts[1:]

    if agy_ok and isinstance(runner, AgyRunner):
        registered = runner.is_mcp_registered()
        if register and not registered:
            registered = runner.ensure_mcp_registered()
        reg_label = (
            "[green]Registered[/green]"
            if registered
            else "[yellow]Not registered (run `agy-translate setup --register`)[/yellow]"
        )
        console.print(f"MCP Server (`agy-translate`): {reg_label}")

    mcp_config = {
        "mcpServers": {
            "agy-translate": {
                "command": mcp_command,
                "args": mcp_args,
            }
        }
    }
    permissions_config = {"permissions": {"allow": SCOPED_ALLOW_RULES}}

    console.print(
        Panel(
            json.dumps(mcp_config, indent=2),
            title="1. Register Local MCP Server (`~/.gemini/config/mcp_config.json`)",
            border_style="cyan",
        )
    )
    console.print(
        Panel(
            json.dumps(permissions_config, indent=2),
            title="2. Scoped Permissions (`~/.gemini/antigravity-cli/settings.json`)",
            border_style="green",
        )
    )
    console.print(
        "Note: Always use scoped `permissions.allow` rules for the 5 `agy-translate` MCP tools "
        "rather than bypassing permission checks."
    )


def main() -> None:
    """Console script entry point."""
    app()


if __name__ == "__main__":
    main()
