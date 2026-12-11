"""Typer + Rich CLI entry point for agy-translate."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from agy_translate import __version__
from agy_translate.agy_runner import (
    AgyRunner,
    StreamEvent,
    build_resume_prompt,
    build_translation_prompt,
)
from agy_translate.config import AppConfig
from agy_translate.mcp_server.server import main as run_mcp_server
from agy_translate.mcp_server.tools import TranslationService
from agy_translate.models import OutputMode

app = typer.Typer(
    name="agy-translate",
    help="Layout-preserving academic PDF translation powered by Google Antigravity CLI (agy).",
    no_args_is_help=True,
)
console = Console()

_MCP_TOOL_NAMES = [
    "inspect_pdf",
    "extract_ir_and_outline",
    "get_section_chunks",
    "save_translated_section",
    "render_translated_pdf",
]


def _get_service() -> TranslationService:
    return TranslationService(AppConfig())


def _get_runner() -> AgyRunner:
    return AgyRunner()


def _execute_agy_with_progress(
    *,
    runner: AgyRunner,
    prompt: str,
    model: str | None,
    effort: str | None,
    cwd: Path | None = None,
) -> int:
    if not runner.is_agy_available():
        console.print(
            "[red]Error:[/red] Official `agy` CLI was not found on PATH.\n"
            "Install Google Antigravity CLI and authenticate (`agy` or `agy acp --login`), "
            "or run `agy-translate setup` for MCP configuration instructions."
        )
        return 1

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
        _run_resume_flow(resume_job, output_dir=None, model=None, effort=None)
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
    if res.skip_reason:
        table.add_row("skip_reason", res.skip_reason)
    console.print(table)

    for warning in res.warnings:
        console.print(f"[yellow]Warning:[/yellow] {warning}")


@app.command()
def translate(
    pdf_path: Annotated[Path, typer.Argument(help="Path to the academic PDF to translate.")],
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
    model: Annotated[
        str | None, typer.Option("--model", help="Optional Gemini model passed to `agy`.")
    ] = None,
    effort: Annotated[
        str | None, typer.Option("--effort", help="Optional reasoning effort passed to `agy`.")
    ] = None,
) -> None:
    """Translate an academic PDF via the unmodified official `agy` runtime."""
    if not pdf_path.is_file():
        console.print(f"[red]Error:[/red] PDF file not found: {pdf_path}")
        raise typer.Exit(1)

    runner = _get_runner()
    prompt = build_translation_prompt(
        pdf_path=pdf_path,
        target_lang=target_lang,
        output_mode=output_mode,
        output_dir=output_dir,
        force_translate=force,
        translate_references=translate_references,
        translate_tables=translate_tables,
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


def _run_resume_flow(
    job_id: str,
    *,
    output_dir: Path | None,
    model: str | None,
    effort: str | None,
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
    runner = _get_runner()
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
) -> None:
    """Resume an interrupted or rate-limited translation job."""
    _run_resume_flow(job_id, output_dir=output_dir, model=model, effort=effort)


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
) -> None:
    """Launch the local FastAPI Web UI with bilingual preview."""
    import uvicorn

    from agy_translate.web.app import create_app

    console.print(f"Starting agy-translate Web UI at [bold]http://{host}:{port}[/bold]")
    uvicorn.run(create_app(), host=host, port=port, log_level="info")


@app.command()
def mcp() -> None:
    """Start the local agy-translate MCP stdio server."""
    run_mcp_server()


@app.command()
def setup() -> None:
    """Check `agy` installation and print scoped Antigravity MCP configuration."""
    runner = _get_runner()
    agy_ok = runner.is_agy_available()
    status_line = "[green]Found on PATH[/green]" if agy_ok else "[yellow]Not found on PATH[/yellow]"
    console.print(f"Antigravity CLI (`agy`): {status_line}")

    mcp_command = str(Path(sys.executable).parent / "agy-translate-mcp")
    mcp_config = {
        "mcpServers": {
            "agy-translate": {
                "command": mcp_command,
                "args": [],
            }
        }
    }
    permissions_config = {
        "permissions": {"allow": [f"mcp__agy-translate__{name}" for name in _MCP_TOOL_NAMES]}
    }

    console.print(
        Panel(
            json.dumps(mcp_config, indent=2),
            title="1. Register Local MCP Server in Antigravity",
            border_style="cyan",
        )
    )
    console.print(
        Panel(
            json.dumps(permissions_config, indent=2),
            title="2. Scoped Least-Privilege Permissions Allowlist",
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
