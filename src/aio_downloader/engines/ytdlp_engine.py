"""yt-dlp engine supporting 1,000+ public video, audio, and playlist platforms."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

from aio_downloader.config import settings
from aio_downloader.engines.base import (
    BaseEngine,
    DownloadResult,
    DRMProtectedError,
    EngineError,
    ProgressCallback,
    ProgressUpdate,
)
from aio_downloader.models import DownloadFormat, DownloadJob, EngineType, MediaFormatOption, MediaInfo
from aio_downloader.security import validate_url

# Common platforms handled best by yt-dlp (yt-dlp supports 1,000+ sites overall)
_YTDLP_HOST_HINTS = (
    "youtube.com", "youtu.be", "music.youtube.com",
    "vimeo.com", "dailymotion.com", "twitch.tv", "clips.twitch.tv",
    "twitter.com", "x.com", "tiktok.com", "instagram.com", "facebook.com", "fb.watch",
    "reddit.com", "v.redd.it", "soundcloud.com", "bandcamp.com", "mixcloud.com",
    "bilibili.com", "nicovideo.jp", "rumble.com", "odysee.com", "archive.org",
    "ted.com", "kick.com", "loom.com", "streamable.com", "peertube",
)


class YtDlpEngine(BaseEngine):
    """Wraps yt-dlp for video/audio extraction across 1,000+ supported sites."""

    engine_type = EngineType.YTDLP
    display_name = "yt-dlp"
    description = "Video, audio, subtitle, and playlist downloader supporting 1,000+ public platforms."

    @classmethod
    def is_available(cls) -> bool:
        try:
            import yt_dlp  # noqa: F401
            return True
        except ImportError:
            return False

    def can_handle(self, url: str) -> bool:
        host = (urlparse(url).hostname or "").lower()
        return any(hint in host for hint in _YTDLP_HOST_HINTS)

    async def probe(self, url: str) -> MediaInfo:
        if not self.is_available():
            raise EngineError("yt-dlp is not installed. Run: pip install yt-dlp")
        safe_url = validate_url(url, allow_private_ips=settings.allow_private_ips, resolve_dns=True)
        info = await asyncio.to_thread(self._probe_sync, safe_url)
        return info

    def _probe_sync(self, url: str) -> MediaInfo:
        import yt_dlp

        opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "extract_flat": "in_playlist",
            "socket_timeout": settings.request_timeout,
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            data = ydl.extract_info(url, download=False)

        if not data:
            raise EngineError("Could not extract media metadata.")

        if data.get("drm") or any(f.get("has_drm") for f in (data.get("formats") or [])):
            return MediaInfo(
                url=url,
                engine=self.engine_type,
                title=data.get("title"),
                is_drm=True,
                is_playlist=data.get("_type") == "playlist",
            )

        formats: list[MediaFormatOption] = []
        for fmt in (data.get("formats") or [])[:40]:
            formats.append(
                MediaFormatOption(
                    format_id=str(fmt.get("format_id", "")),
                    ext=fmt.get("ext"),
                    resolution=fmt.get("resolution") or (
                        f"{fmt['height']}p" if fmt.get("height") else None
                    ),
                    filesize=fmt.get("filesize") or fmt.get("filesize_approx"),
                    note=fmt.get("format_note"),
                )
            )

        return MediaInfo(
            url=url,
            engine=self.engine_type,
            title=data.get("title"),
            uploader=data.get("uploader") or data.get("channel"),
            duration=data.get("duration"),
            thumbnail=data.get("thumbnail"),
            is_playlist=data.get("_type") == "playlist",
            is_drm=False,
            formats=formats,
            extra={
                "extractor": data.get("extractor_key"),
                "entry_count": len(data.get("entries") or []) if data.get("_type") == "playlist" else None,
            },
        )

    async def download(
        self,
        job: DownloadJob,
        output_dir: Path,
        on_progress: Optional[ProgressCallback] = None,
    ) -> DownloadResult:
        if not self.is_available():
            raise EngineError("yt-dlp is not installed. Run: pip install yt-dlp")
        safe_url = validate_url(job.url, allow_private_ips=settings.allow_private_ips, resolve_dns=True)
        output_dir.mkdir(parents=True, exist_ok=True)
        return await asyncio.to_thread(self._download_sync, safe_url, job, output_dir, on_progress)

    def _build_format_selector(self, job: DownloadJob, *, has_ffmpeg: bool = True) -> str:
        max_h = None
        if job.quality:
            digits = "".join(ch for ch in job.quality if ch.isdigit())
            if digits:
                max_h = int(digits)

        if job.format in {DownloadFormat.AUDIO_MP3, DownloadFormat.AUDIO_M4A}:
            return "bestaudio/best"

        if not has_ffmpeg:
            if job.format == DownloadFormat.VIDEO_MP4:
                if max_h:
                    return f"best[ext=mp4][height<={max_h}]/best[height<={max_h}]/best"
                return "best[ext=mp4]/best"
            if max_h:
                return f"best[height<={max_h}]/best"
            return "best"

        if job.format == DownloadFormat.VIDEO_MP4:
            if max_h:
                return f"bestvideo[ext=mp4][height<={max_h}]+bestaudio[ext=m4a]/best[ext=mp4][height<={max_h}]/best"
            return "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"

        if max_h:
            return f"bestvideo[height<={max_h}]+bestaudio/best[height<={max_h}]/best"
        return "bestvideo+bestaudio/best"

    def _download_sync(
        self,
        url: str,
        job: DownloadJob,
        output_dir: Path,
        on_progress: Optional[ProgressCallback],
    ) -> DownloadResult:
        import yt_dlp

        has_ffmpeg = shutil.which("ffmpeg") is not None
        captured_path: list[Path] = []

        def progress_hook(d: dict[str, Any]) -> None:
            status = d.get("status")
            if status == "downloading" and on_progress:
                downloaded = int(d.get("downloaded_bytes") or 0)
                total = d.get("total_bytes") or d.get("total_bytes_estimate")
                filename = Path(d.get("filename", "")).name or None
                on_progress(
                    ProgressUpdate(
                        downloaded_bytes=downloaded,
                        total_bytes=int(total) if total else None,
                        speed_bps=d.get("speed"),
                        eta_seconds=d.get("eta"),
                        filename=filename,
                    )
                )
            elif status == "finished":
                fn = d.get("filename")
                if fn:
                    captured_path.append(Path(fn))

        opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": not job.playlist,
            "format": self._build_format_selector(job, has_ffmpeg=has_ffmpeg),
            "outtmpl": str(output_dir / "%(title).150B [%(id)s].%(ext)s"),
            "restrictfilenames": False,
            "windowsfilenames": True,
            "progress_hooks": [progress_hook],
            "socket_timeout": settings.request_timeout,
            "retries": settings.max_retries,
            "allow_unplayable_formats": False,
        }

        postprocessors: list[dict[str, Any]] = []
        if has_ffmpeg:
            if job.format == DownloadFormat.AUDIO_MP3:
                postprocessors.append(
                    {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}
                )
            elif job.format == DownloadFormat.AUDIO_M4A:
                postprocessors.append(
                    {"key": "FFmpegExtractAudio", "preferredcodec": "m4a", "preferredquality": "192"}
                )
            elif job.format == DownloadFormat.VIDEO_MP4:
                opts["merge_output_format"] = "mp4"

        if job.subtitles:
            opts["writesubtitles"] = True
            opts["writeautomaticsub"] = True
            opts["subtitleslangs"] = ["en.*"]

        if postprocessors:
            opts["postprocessors"] = postprocessors

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
                if not info:
                    raise EngineError("Failed to retrieve media info.")
                if info.get("drm") or any(f.get("has_drm") for f in (info.get("formats") or [])):
                    raise DRMProtectedError("This media is DRM-protected and will not be downloaded.")

                if on_progress and info.get("title"):
                    on_progress(ProgressUpdate(title=info.get("title")))

                info = ydl.extract_info(url, download=True)
                title = info.get("title") if isinstance(info, dict) else None

                if isinstance(info, dict) and info.get("requested_downloads"):
                    req_path = info["requested_downloads"][0].get("filepath")
                    if req_path:
                        captured_path.append(Path(req_path))
        except yt_dlp.utils.DownloadError as exc:
            raise EngineError(str(exc)) from exc

        if captured_path:
            final_path = captured_path[-1]
        else:
            files = sorted(output_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)
            if not files:
                raise EngineError("yt-dlp completed but no output file was found.")
            final_path = files[0]

        size = final_path.stat().st_size if final_path.exists() else 0
        return DownloadResult(
            filepath=final_path,
            filename=final_path.name,
            total_bytes=size,
            title=title or final_path.stem,
        )
