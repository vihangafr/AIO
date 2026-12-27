"""Abstract base class for downloader engines."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from aio_downloader.models import DownloadJob, EngineType, MediaInfo


@dataclass
class ProgressUpdate:
    downloaded_bytes: int = 0
    total_bytes: Optional[int] = None
    speed_bps: Optional[float] = None
    eta_seconds: Optional[float] = None
    filename: Optional[str] = None
    title: Optional[str] = None


@dataclass
class DownloadResult:
    filepath: Path
    filename: str
    total_bytes: int
    title: Optional[str] = None
    sha256: Optional[str] = None


ProgressCallback = Callable[[ProgressUpdate], None]


class EngineError(RuntimeError):
    """Raised when an engine fails to probe or download a URL."""


class DRMProtectedError(EngineError):
    """Raised when content is DRM-protected and therefore skipped."""


class BaseEngine(ABC):
    """Contract implemented by all downloader engines."""

    engine_type: EngineType
    display_name: str
    description: str

    @abstractmethod
    def can_handle(self, url: str) -> bool:
        """Return True if this engine is a good default match for `url`."""

    @abstractmethod
    async def probe(self, url: str) -> MediaInfo:
        """Inspect metadata without downloading the media."""

    @abstractmethod
    async def download(
        self,
        job: DownloadJob,
        output_dir: Path,
        on_progress: Optional[ProgressCallback] = None,
    ) -> DownloadResult:
        """Download the resource for `job` into `output_dir`."""

    @classmethod
    def is_available(cls) -> bool:
        """Return True if required third-party dependencies are installed."""
        return True
