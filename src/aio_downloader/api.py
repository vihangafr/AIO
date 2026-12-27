"""FastAPI REST API and static Web UI server for AIO Downloader."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from pydantic import BaseModel, Field

from aio_downloader import __version__
from aio_downloader.config import settings
from aio_downloader.engines.base import EngineError
from aio_downloader.manager import DownloadManager
from aio_downloader.models import DownloadFormat, DownloadJob, DownloadRequest, EngineType, JobStatus, MediaInfo
from aio_downloader.security import UnsafeURLError

STATIC_DIR = Path(__file__).parent / "static"


class BatchDownloadRequest(BaseModel):
    urls: list[str] = Field(..., min_length=1, max_length=100)
    engine: EngineType = EngineType.AUTO
    format: DownloadFormat = DownloadFormat.BEST
    quality: str | None = None
    subfolder: str | None = Field(default=None, max_length=128)
    playlist: bool = False
    subtitles: bool = False


class BatchDownloadResponse(BaseModel):
    queued: list[DownloadJob]
    errors: list[dict[str, str]]


def create_app(manager: DownloadManager | None = None) -> FastAPI:
    settings.ensure_dirs()
    app = FastAPI(
        title="AIO Downloader",
        version=__version__,
        description="Unified All-in-One media and file downloader powered by yt-dlp, gallery-dl, and resumable HTTP streaming.",
    )
    app.state.manager = manager or DownloadManager()

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", response_class=HTMLResponse)
    async def index() -> HTMLResponse:
        html_path = STATIC_DIR / "index.html"
        if not html_path.exists():
            return HTMLResponse("<h1>AIO Downloader</h1><p>UI file missing.</p>")
        return HTMLResponse(html_path.read_text(encoding="utf-8"))

    @app.get("/favicon.svg")
    async def favicon() -> FileResponse:
        icon_path = STATIC_DIR / "favicon.svg"
        if not icon_path.exists():
            raise HTTPException(status_code=404, detail="Favicon not found.")
        return FileResponse(icon_path, media_type="image/svg+xml")

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/engines")
    async def list_engines() -> list[dict[str, object]]:
        return app.state.manager.router.list_engines()

    @app.get("/api/probe", response_model=MediaInfo)
    async def probe(
        url: str = Query(..., min_length=1, max_length=4096),
        engine: EngineType = Query(default=EngineType.AUTO),
    ) -> MediaInfo:
        try:
            return await app.state.manager.probe(url, engine)
        except UnsafeURLError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except EngineError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/downloads", response_model=DownloadJob, status_code=201)
    async def create_download(req: DownloadRequest) -> DownloadJob:
        try:
            return app.state.manager.enqueue(req)
        except UnsafeURLError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/downloads/batch", response_model=BatchDownloadResponse, status_code=201)
    async def create_batch_downloads(req: BatchDownloadRequest) -> BatchDownloadResponse:
        queued: list[DownloadJob] = []
        errors: list[dict[str, str]] = []
        for raw in req.urls:
            url = raw.strip()
            if not url or url.startswith("#"):
                continue
            try:
                job = app.state.manager.enqueue(
                    DownloadRequest(
                        url=url,
                        engine=req.engine,
                        format=req.format,
                        quality=req.quality,
                        subfolder=req.subfolder,
                        playlist=req.playlist,
                        subtitles=req.subtitles,
                    )
                )
                queued.append(job)
            except (UnsafeURLError, ValueError) as exc:
                errors.append({"url": url, "error": str(exc)})
        return BatchDownloadResponse(queued=queued, errors=errors)

    @app.get("/api/downloads", response_model=list[DownloadJob])
    async def list_downloads() -> list[DownloadJob]:
        return app.state.manager.list_jobs()

    @app.delete("/api/downloads")
    async def clear_downloads(status: JobStatus | None = Query(default=None)) -> dict[str, int]:
        jobs = app.state.manager.list_jobs()
        removed = 0
        for job in jobs:
            if status is None or job.status == status:
                if app.state.manager.delete(job.id):
                    removed += 1
        return {"deleted": removed}

    @app.get("/api/downloads/{job_id}", response_model=DownloadJob)
    async def get_download(job_id: str) -> DownloadJob:
        job = app.state.manager.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found.")
        return job

    @app.post("/api/downloads/{job_id}/cancel")
    async def cancel_download(job_id: str) -> dict[str, bool]:
        if not app.state.manager.get_job(job_id):
            raise HTTPException(status_code=404, detail="Job not found.")
        return {"cancelled": app.state.manager.cancel(job_id)}

    @app.post("/api/downloads/{job_id}/retry", response_model=DownloadJob, status_code=201)
    async def retry_download(job_id: str) -> DownloadJob:
        job = app.state.manager.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found.")
        try:
            return app.state.manager.enqueue(
                DownloadRequest(
                    url=job.url,
                    engine=job.engine,
                    format=job.format,
                    quality=job.quality,
                    subfolder=job.subfolder,
                    expected_sha256=job.expected_sha256,
                    playlist=job.playlist,
                    subtitles=job.subtitles,
                )
            )
        except (UnsafeURLError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/downloads/{job_id}")
    async def delete_download(job_id: str) -> dict[str, bool]:
        if not app.state.manager.delete(job_id):
            raise HTTPException(status_code=404, detail="Job not found.")
        return {"deleted": True}

    @app.get("/api/downloads/{job_id}/file")
    async def fetch_file(job_id: str) -> FileResponse:
        job = app.state.manager.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found.")
        if job.status != JobStatus.COMPLETED or not job.filepath:
            raise HTTPException(status_code=409, detail="File is not ready for download.")

        path = Path(job.filepath).resolve()
        base = app.state.manager.download_dir.resolve()
        try:
            path.relative_to(base)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail="Access denied.") from exc

        if not path.is_file():
            raise HTTPException(status_code=404, detail="Downloaded file no longer exists on disk.")
        return FileResponse(path, filename=job.filename or path.name)

    return app


app = create_app()
