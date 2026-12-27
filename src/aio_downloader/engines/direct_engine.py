"""Direct HTTP/HTTPS streaming downloader with Range resume and SHA-256 verification."""

from __future__ import annotations

import asyncio
import hashlib
import mimetypes
import re
import time
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlparse

import aiofiles
import httpx

from aio_downloader.config import settings
from aio_downloader.engines.base import BaseEngine, DownloadResult, EngineError, ProgressCallback, ProgressUpdate
from aio_downloader.models import DownloadJob, EngineType, MediaInfo
from aio_downloader.security import sanitize_filename, validate_url

_DIRECT_EXTENSIONS = {
    ".zip", ".tar", ".gz", ".bz2", ".xz", ".7z", ".rar",
    ".pdf", ".epub", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".txt", ".json", ".xml",
    ".mp4", ".mkv", ".webm", ".mov", ".avi",
    ".mp3", ".m4a", ".flac", ".wav", ".ogg", ".opus",
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".avif",
    ".iso", ".dmg", ".exe", ".msi", ".deb", ".rpm", ".appimage", ".apk",
    ".whl", ".bin",
}

_CONTENT_DISPOSITION_RE = re.compile(r'filename\*?=(?:UTF-8\'\')?"?([^\";]+)"?', re.IGNORECASE)


def _filename_from_response(url: str, headers: httpx.Headers) -> str:
    cd = headers.get("content-disposition", "")
    match = _CONTENT_DISPOSITION_RE.search(cd)
    if match:
        candidate = unquote(match.group(1).strip())
        if candidate:
            return sanitize_filename(candidate)

    parsed_name = unquote(Path(urlparse(url).path).name)
    if parsed_name:
        name = sanitize_filename(parsed_name)
        if not Path(name).suffix:
            content_type = headers.get("content-type", "").split(";")[0].strip()
            ext = mimetypes.guess_extension(content_type) if content_type else None
            if ext:
                name = f"{name}{ext}"
        return name

    content_type = headers.get("content-type", "").split(";")[0].strip()
    ext = mimetypes.guess_extension(content_type) if content_type else None
    return f"download{ext or ''}"


def _unique_path(directory: Path, filename: str) -> Path:
    candidate = directory / filename
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    counter = 1
    while True:
        alt = directory / f"{stem} ({counter}){suffix}"
        if not alt.exists():
            return alt
        counter += 1


class DirectHTTPEngine(BaseEngine):
    """Downloads direct HTTP/HTTPS files with streaming, resume support, retries, and SHA-256."""

    engine_type = EngineType.DIRECT
    display_name = "Direct HTTP"
    description = "Streaming HTTP/HTTPS file downloader with Range resume, retries, and SHA-256 verification."

    def can_handle(self, url: str) -> bool:
        path = urlparse(url).path.lower()
        return any(path.endswith(ext) for ext in _DIRECT_EXTENSIONS)

    async def probe(self, url: str) -> MediaInfo:
        safe_url = validate_url(url, allow_private_ips=settings.allow_private_ips, resolve_dns=True)
        headers = {"User-Agent": settings.user_agent}
        async with httpx.AsyncClient(
            follow_redirects=True,
            timeout=settings.request_timeout,
            headers=headers,
        ) as client:
            response = await client.head(safe_url)
            if response.status_code >= 400 or response.status_code == 405:
                async with client.stream("GET", safe_url, headers={"Range": "bytes=0-0"}) as get_resp:
                    get_resp.raise_for_status()
                    response_headers = get_resp.headers
            else:
                response_headers = response.headers

        content_length = response_headers.get("content-length")
        total_size = int(content_length) if content_length and content_length.isdigit() else None
        content_range = response_headers.get("content-range", "")
        if "/" in content_range:
            cr_total = content_range.rsplit("/", 1)[-1].strip()
            if cr_total.isdigit():
                total_size = int(cr_total)

        filename = _filename_from_response(safe_url, response_headers)
        return MediaInfo(
            url=safe_url,
            engine=self.engine_type,
            title=filename,
            content_type=response_headers.get("content-type"),
            filesize=total_size,
            extra={"accept_ranges": response_headers.get("accept-ranges", "").lower() == "bytes"},
        )

    async def download(
        self,
        job: DownloadJob,
        output_dir: Path,
        on_progress: Optional[ProgressCallback] = None,
    ) -> DownloadResult:
        safe_url = validate_url(job.url, allow_private_ips=settings.allow_private_ips, resolve_dns=True)
        output_dir.mkdir(parents=True, exist_ok=True)
        base_headers = {"User-Agent": settings.user_agent}

        last_exc: Exception | None = None
        for attempt in range(1, settings.max_retries + 1):
            try:
                return await self._download_once(
                    safe_url=safe_url,
                    output_dir=output_dir,
                    expected_sha256=job.expected_sha256,
                    base_headers=base_headers,
                    on_progress=on_progress,
                )
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last_exc = exc
                if attempt < settings.max_retries:
                    await asyncio.sleep(min(2 ** attempt, 8))
            except EngineError:
                raise
            except Exception as exc:
                raise EngineError(f"Direct download failed: {exc}") from exc

        raise EngineError(f"Direct download failed after {settings.max_retries} attempts: {last_exc}")

    async def _download_once(
        self,
        *,
        safe_url: str,
        output_dir: Path,
        expected_sha256: Optional[str],
        base_headers: dict[str, str],
        on_progress: Optional[ProgressCallback],
    ) -> DownloadResult:
        async with httpx.AsyncClient(
            follow_redirects=True,
            timeout=settings.request_timeout,
            headers=base_headers,
        ) as client:
            filename_hint = sanitize_filename(unquote(Path(urlparse(safe_url).path).name) or "download")
            part_path = output_dir / f"{filename_hint}.part"
            existing_bytes = part_path.stat().st_size if part_path.exists() else 0

            req_headers = {}
            if existing_bytes > 0:
                req_headers["Range"] = f"bytes={existing_bytes}-"

            async with client.stream("GET", safe_url, headers=req_headers) as response:
                if response.status_code == 416 and existing_bytes > 0:
                    existing_bytes = 0
                    part_path.unlink(missing_ok=True)
                    raise httpx.TransportError("Range not satisfiable; restarting download.")

                response.raise_for_status()

                final_url = str(response.url)
                validate_url(final_url, allow_private_ips=settings.allow_private_ips)

                resumed = response.status_code == 206 and existing_bytes > 0
                if not resumed and existing_bytes > 0:
                    existing_bytes = 0

                filename = _filename_from_response(final_url, response.headers)
                if filename != filename_hint and not resumed:
                    part_path = output_dir / f"{filename}.part"

                content_length = response.headers.get("content-length")
                total_bytes: Optional[int] = None
                if content_length and content_length.isdigit():
                    total_bytes = int(content_length) + (existing_bytes if resumed else 0)
                if total_bytes and total_bytes > settings.max_file_size_bytes:
                    raise EngineError(
                        f"File size ({total_bytes} bytes) exceeds limit ({settings.max_file_size_bytes} bytes)."
                    )

                mode = "ab" if resumed else "wb"
                downloaded = existing_bytes
                started = time.monotonic()
                last_report = 0.0

                async with aiofiles.open(part_path, mode) as fp:
                    async for chunk in response.aiter_bytes(chunk_size=settings.chunk_size):
                        downloaded += len(chunk)
                        if downloaded > settings.max_file_size_bytes:
                            raise EngineError("Download aborted: file exceeded configured size limit.")
                        await fp.write(chunk)

                        now = time.monotonic()
                        if on_progress and (now - last_report >= 0.15 or (total_bytes and downloaded >= total_bytes)):
                            elapsed = max(now - started, 1e-6)
                            speed = (downloaded - existing_bytes) / elapsed
                            eta = ((total_bytes - downloaded) / speed) if (total_bytes and speed > 0) else None
                            on_progress(
                                ProgressUpdate(
                                    downloaded_bytes=downloaded,
                                    total_bytes=total_bytes,
                                    speed_bps=speed,
                                    eta_seconds=eta,
                                    filename=filename,
                                    title=filename,
                                )
                            )
                            last_report = now

        digest = await asyncio.to_thread(_compute_sha256, part_path)
        if expected_sha256 and digest.lower() != expected_sha256.lower():
            part_path.unlink(missing_ok=True)
            raise EngineError(
                f"SHA-256 checksum mismatch: expected {expected_sha256.lower()}, got {digest.lower()}."
            )

        final_path = _unique_path(output_dir, filename)
        part_path.replace(final_path)

        return DownloadResult(
            filepath=final_path,
            filename=final_path.name,
            total_bytes=final_path.stat().st_size,
            title=final_path.name,
            sha256=digest,
        )


def _compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        for block in iter(lambda: fp.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()
