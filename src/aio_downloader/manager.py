"""Async download queue manager with concurrency control, cancellation, and persistence."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from aio_downloader.config import settings
from aio_downloader.engines.base import DRMProtectedError, EngineError, ProgressUpdate
from aio_downloader.models import DownloadJob, DownloadRequest, JobStatus, MediaInfo
from aio_downloader.router import EngineRouter
from aio_downloader.security import resolve_output_dir, validate_url


class DownloadManager:
    """Coordinates download jobs, progress updates, cancellation, and history persistence."""

    def __init__(
        self,
        router: EngineRouter | None = None,
        download_dir: Path | None = None,
        history_file: Path | None = None,
        max_concurrent: int | None = None,
    ) -> None:
        self.router = router or EngineRouter()
        self.download_dir = (download_dir or settings.download_dir).resolve()
        self.history_file = history_file or (settings.data_dir / "jobs.json")
        self.max_concurrent = max_concurrent or settings.max_concurrent
        self._semaphore = asyncio.Semaphore(self.max_concurrent)
        self._jobs: dict[str, DownloadJob] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._load_history()

    def _load_history(self) -> None:
        if not self.history_file.exists():
            return
        try:
            raw = json.loads(self.history_file.read_text(encoding="utf-8"))
            for item in raw:
                job = DownloadJob.model_validate(item)
                if job.status in {JobStatus.QUEUED, JobStatus.PROBING, JobStatus.DOWNLOADING}:
                    job.status = JobStatus.FAILED
                    job.error = "Interrupted by server restart."
                self._jobs[job.id] = job
        except Exception:
            self._jobs = {}

    def _save_history(self) -> None:
        try:
            self.history_file.parent.mkdir(parents=True, exist_ok=True)
            data = [j.model_dump(mode="json") for j in self._jobs.values()]
            self.history_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def list_jobs(self) -> list[DownloadJob]:
        return sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)

    def get_job(self, job_id: str) -> Optional[DownloadJob]:
        return self._jobs.get(job_id)

    async def probe(self, url: str, engine_type=None) -> MediaInfo:
        safe_url = validate_url(url, allow_private_ips=settings.allow_private_ips)
        from aio_downloader.models import EngineType

        engine = self.router.resolve(safe_url, engine_type or EngineType.AUTO)
        return await engine.probe(safe_url)

    def enqueue(self, req: DownloadRequest) -> DownloadJob:
        safe_url = validate_url(req.url, allow_private_ips=settings.allow_private_ips)
        engine = self.router.resolve(safe_url, req.engine)
        job = DownloadJob(
            url=safe_url,
            engine=req.engine,
            resolved_engine=engine.engine_type,
            format=req.format,
            quality=req.quality,
            subfolder=req.subfolder,
            expected_sha256=req.expected_sha256,
            playlist=req.playlist,
            subtitles=req.subtitles,
            status=JobStatus.QUEUED,
        )
        self._jobs[job.id] = job
        self._save_history()

        task = asyncio.create_task(self._run_job(job.id))
        self._tasks[job.id] = task
        return job

    def cancel(self, job_id: str) -> bool:
        job = self._jobs.get(job_id)
        if not job:
            return False
        task = self._tasks.get(job_id)
        if task and not task.done():
            task.cancel()
        if job.status in {JobStatus.QUEUED, JobStatus.PROBING, JobStatus.DOWNLOADING}:
            job.status = JobStatus.CANCELLED
            job.error = "Cancelled by user."
            job.touch()
            self._save_history()
            return True
        return False

    def delete(self, job_id: str) -> bool:
        if job_id not in self._jobs:
            return False
        self.cancel(job_id)
        self._tasks.pop(job_id, None)
        self._jobs.pop(job_id, None)
        self._save_history()
        return True

    async def _run_job(self, job_id: str) -> None:
        job = self._jobs.get(job_id)
        if not job:
            return

        async with self._semaphore:
            try:
                engine = self.router.resolve(job.url, job.engine)
                job.resolved_engine = engine.engine_type
                job.status = JobStatus.DOWNLOADING
                job.touch()

                out_dir = resolve_output_dir(self.download_dir, job.subfolder)

                def on_progress(update: ProgressUpdate) -> None:
                    job.downloaded_bytes = update.downloaded_bytes
                    if update.total_bytes is not None:
                        job.total_bytes = update.total_bytes
                        if update.total_bytes > 0:
                            job.progress = round(min(100.0, (update.downloaded_bytes / update.total_bytes) * 100.0), 2)
                    if update.speed_bps is not None:
                        job.speed_bps = update.speed_bps
                    if update.eta_seconds is not None:
                        job.eta_seconds = update.eta_seconds
                    if update.filename:
                        job.filename = update.filename
                    if update.title:
                        job.title = update.title
                    job.touch()

                result = await engine.download(job, out_dir, on_progress=on_progress)
                job.status = JobStatus.COMPLETED
                job.filepath = str(result.filepath)
                job.filename = result.filename
                job.title = result.title or job.title or result.filename
                job.total_bytes = result.total_bytes
                job.downloaded_bytes = result.total_bytes
                job.progress = 100.0
                job.speed_bps = None
                job.eta_seconds = 0.0
                job.sha256 = result.sha256
                job.completed_at = datetime.now(timezone.utc)
                job.touch()
            except asyncio.CancelledError:
                job.status = JobStatus.CANCELLED
                job.error = "Cancelled by user."
                job.touch()
                raise
            except (DRMProtectedError, EngineError, ValueError) as exc:
                job.status = JobStatus.FAILED
                job.error = str(exc)
                job.touch()
            except Exception as exc:
                job.status = JobStatus.FAILED
                job.error = f"Unexpected error: {exc}"
                job.touch()
            finally:
                self._tasks.pop(job_id, None)
                self._save_history()
