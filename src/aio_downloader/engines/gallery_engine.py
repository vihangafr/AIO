"""gallery-dl engine for public image galleries, boards, and photo collections."""

from __future__ import annotations

import asyncio
import importlib.util
import shutil
import sys
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from aio_downloader.config import settings
from aio_downloader.engines.base import BaseEngine, DownloadResult, EngineError, ProgressCallback, ProgressUpdate
from aio_downloader.models import DownloadJob, EngineType, MediaInfo
from aio_downloader.security import validate_url

_GALLERY_HOST_HINTS = (
    "imgur.com", "flickr.com", "pinterest.com", "pin.it",
    "deviantart.com", "artstation.com", "pixiv.net", "behance.net",
    "tumblr.com", "unsplash.com", "pexels.com", "wikimedia.org",
    "500px.com", "danbooru.donmai.us", "gelbooru.com", "wallhaven.cc",
)


class GalleryDLEngine(BaseEngine):
    """Wraps gallery-dl CLI to download image galleries and photo collections."""

    engine_type = EngineType.GALLERY
    display_name = "gallery-dl"
    description = "Image gallery and photo collection downloader supporting hundreds of public sites."

    @classmethod
    def is_available(cls) -> bool:
        return shutil.which("gallery-dl") is not None or importlib.util.find_spec("gallery_dl") is not None

    def can_handle(self, url: str) -> bool:
        host = (urlparse(url).hostname or "").lower()
        return any(hint in host for hint in _GALLERY_HOST_HINTS)

    async def probe(self, url: str) -> MediaInfo:
        safe_url = validate_url(url, allow_private_ips=settings.allow_private_ips, resolve_dns=True)
        return MediaInfo(
            url=safe_url,
            engine=self.engine_type,
            title=urlparse(safe_url).netloc or safe_url,
            is_playlist=True,
            extra={"gallery_dl_available": self.is_available()},
        )

    async def download(
        self,
        job: DownloadJob,
        output_dir: Path,
        on_progress: Optional[ProgressCallback] = None,
    ) -> DownloadResult:
        if not self.is_available():
            raise EngineError("gallery-dl is not installed. Run: pip install gallery-dl")

        safe_url = validate_url(job.url, allow_private_ips=settings.allow_private_ips, resolve_dns=True)
        output_dir.mkdir(parents=True, exist_ok=True)
        before = {p for p in output_dir.rglob("*") if p.is_file()}

        binary = shutil.which("gallery-dl")
        base_cmd = [binary] if binary else [sys.executable, "-m", "gallery_dl"]
        cmd = [*base_cmd, "--destination", str(output_dir), "--", safe_url]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        stdout_lines: list[str] = []
        assert proc.stdout is not None
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
            text = line.decode("utf-8", errors="replace").strip()
            if text:
                stdout_lines.append(text)
                if on_progress:
                    on_progress(ProgressUpdate(filename=Path(text).name, title=f"Downloaded {len(stdout_lines)} item(s)"))

        stderr_bytes = await proc.stderr.read() if proc.stderr else b""
        rc = await proc.wait()
        if rc != 0:
            err = stderr_bytes.decode("utf-8", errors="replace").strip() or f"exit code {rc}"
            raise EngineError(f"gallery-dl failed: {err}")

        after = {p for p in output_dir.rglob("*") if p.is_file()}
        new_files = sorted(after - before, key=lambda p: p.stat().st_mtime, reverse=True)
        if not new_files:
            raise EngineError("gallery-dl finished but no new files were downloaded.")

        total_bytes = sum(p.stat().st_size for p in new_files)
        primary = new_files[0]
        label = primary.name if len(new_files) == 1 else f"{len(new_files)} gallery files ({primary.parent.name})"
        return DownloadResult(
            filepath=primary if len(new_files) == 1 else primary.parent,
            filename=label,
            total_bytes=total_bytes,
            title=label,
        )
