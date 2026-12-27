"""Rich CLI interface for AIO Downloader."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

import typer
import uvicorn
from rich.console import Console
from rich.progress import BarColumn, DownloadColumn, Progress, TextColumn, TimeRemainingColumn, TransferSpeedColumn
from rich.table import Table

from aio_downloader.config import settings
from aio_downloader.engines.base import DRMProtectedError, EngineError, ProgressUpdate
from aio_downloader.models import DownloadFormat, DownloadJob, EngineType
from aio_downloader.router import EngineRouter
from aio_downloader.security import UnsafeURLError, resolve_output_dir, validate_url

app = typer.Typer(name="aio", help="AIO Downloader — unified media & file downloader CLI.", no_args_is_help=True)
console = Console()


@app.command()
def engines() -> None:
    """List available downloader engines and their status."""
    router = EngineRouter()
    table = Table(title="AIO Downloader Engines")
    table.add_column("ID", style="cyan", no_wrap=True)
    table.add_column("Name", style="bold")
    table.add_column("Status")
    table.add_column("Description")
    for info in router.list_engines():
        status = "[green]available[/green]" if info["available"] else "[red]missing[/red]"
        table.add_row(str(info["id"]), str(info["name"]), status, str(info["description"]))
    console.print(table)


@app.command()
def info(
    url: str = typer.Argument(..., help="URL to inspect."),
    engine: EngineType = typer.Option(EngineType.AUTO, "--engine", "-e", help="Force a specific engine."),
) -> None:
    """Inspect metadata for a URL without downloading."""
    router = EngineRouter()
    try:
        safe_url = validate_url(url, allow_private_ips=settings.allow_private_ips)
        resolved = router.resolve(safe_url, engine)
        media = asyncio.run(resolved.probe(safe_url))
    except (UnsafeURLError, EngineError) as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=1)

    table = Table(title=media.title or "Media Info", show_header=False)
    table.add_row("URL", media.url)
    table.add_row("Engine", media.engine.value)
    if media.uploader:
        table.add_row("Uploader", media.uploader)
    if media.duration:
        table.add_row("Duration", f"{media.duration:.1f}s")
    if media.filesize:
        table.add_row("Size", f"{media.filesize:,} bytes")
    if media.content_type:
        table.add_row("Content-Type", media.content_type)
    table.add_row("Playlist", "yes" if media.is_playlist else "no")
    table.add_row("DRM Protected", "[red]yes (unsupported)[/red]" if media.is_drm else "no")
    console.print(table)


@app.command()
def download(
    url: str = typer.Argument(..., help="URL to download."),
    output: Path = typer.Option(Path("downloads"), "--output", "-o", help="Output directory."),
    engine: EngineType = typer.Option(EngineType.AUTO, "--engine", "-e", help="Force a specific engine."),
    fmt: DownloadFormat = typer.Option(DownloadFormat.BEST, "--format", "-f", help="Preferred output format."),
    quality: Optional[str] = typer.Option(None, "--quality", "-q", help="Max video height, e.g. 1080 or 720."),
    playlist: bool = typer.Option(False, "--playlist", help="Allow downloading full playlists."),
    subtitles: bool = typer.Option(False, "--subtitles", help="Download available subtitles."),
    sha256: Optional[str] = typer.Option(None, "--sha256", help="Verify direct download against SHA-256."),
) -> None:
    """Download a single URL using the best available engine."""
    router = EngineRouter()
    try:
        safe_url = validate_url(url, allow_private_ips=settings.allow_private_ips)
        resolved = router.resolve(safe_url, engine)
        out_dir = resolve_output_dir(output, None)
    except (UnsafeURLError, ValueError) as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=1)

    job = DownloadJob(
        url=safe_url,
        engine=engine,
        resolved_engine=resolved.engine_type,
        format=fmt,
        quality=quality,
        playlist=playlist,
        subtitles=subtitles,
        expected_sha256=sha256,
    )

    console.print(f"[cyan]Engine:[/cyan] {resolved.display_name} -> {out_dir}")
    with Progress(
        TextColumn("[bold blue]{task.fields[name]}"),
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        TimeRemainingColumn(),
        console=console,
    ) as progress:
        task_id = progress.add_task("dl", total=None, name=resolved.display_name)

        def on_progress(upd: ProgressUpdate) -> None:
            kwargs: dict[str, object] = {"completed": upd.downloaded_bytes}
            if upd.total_bytes:
                kwargs["total"] = upd.total_bytes
            if upd.filename:
                kwargs["name"] = upd.filename[:40]
            progress.update(task_id, **kwargs)

        try:
            result = asyncio.run(resolved.download(job, out_dir, on_progress=on_progress))
        except (DRMProtectedError, EngineError, UnsafeURLError) as exc:
            console.print(f"[red]Failed:[/red] {exc}")
            raise typer.Exit(code=1)

    console.print(f"[green]Saved:[/green] {result.filepath} ({result.total_bytes:,} bytes)")
    if result.sha256:
        console.print(f"[dim]SHA-256: {result.sha256}[/dim]")


@app.command()
def batch(
    file: Path = typer.Argument(..., exists=True, readable=True, help="Text file with one URL per line."),
    output: Path = typer.Option(Path("downloads"), "--output", "-o", help="Output directory."),
    engine: EngineType = typer.Option(EngineType.AUTO, "--engine", "-e", help="Force a specific engine."),
    fmt: DownloadFormat = typer.Option(DownloadFormat.BEST, "--format", "-f", help="Preferred output format."),
) -> None:
    """Download multiple URLs sequentially from a text file."""
    lines = [
        ln.strip()
        for ln in file.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    if not lines:
        console.print("[yellow]No URLs found in file.[/yellow]")
        return

    router = EngineRouter()
    out_dir = resolve_output_dir(output, None)
    succeeded = 0
    for idx, url in enumerate(lines, start=1):
        console.print(f"\n[bold][{idx}/{len(lines)}][/bold] {url}")
        try:
            safe_url = validate_url(url, allow_private_ips=settings.allow_private_ips)
            resolved = router.resolve(safe_url, engine)
            job = DownloadJob(url=safe_url, engine=engine, resolved_engine=resolved.engine_type, format=fmt)
            result = asyncio.run(resolved.download(job, out_dir))
            console.print(f"  [green]OK:[/green] {result.filepath}")
            succeeded += 1
        except Exception as exc:
            console.print(f"  [red]FAIL:[/red] {exc}")

    console.print(f"\nDone: {succeeded}/{len(lines)} succeeded.")


@app.command()
def serve(
    host: str = typer.Option(settings.host, "--host", "-h", help="Bind address."),
    port: int = typer.Option(settings.port, "--port", "-p", help="Bind port."),
) -> None:
    """Start the AIO Downloader Web UI and REST API server."""
    console.print(f"[green]Starting AIO Downloader server[/green] at http://{host}:{port}")
    uvicorn.run("aio_downloader.api:app", host=host, port=port, reload=False)
