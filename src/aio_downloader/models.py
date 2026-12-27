"""Pydantic models shared across engines, manager, API, and CLI."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from uuid import uuid4

from pydantic import BaseModel, Field


class JobStatus(str, Enum):
    QUEUED = "queued"
    PROBING = "probing"
    DOWNLOADING = "downloading"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class EngineType(str, Enum):
    AUTO = "auto"
    YTDLP = "ytdlp"
    GALLERY = "gallery"
    DIRECT = "direct"


class DownloadFormat(str, Enum):
    BEST = "best"
    VIDEO_MP4 = "mp4"
    AUDIO_MP3 = "mp3"
    AUDIO_M4A = "m4a"
    ORIGINAL = "original"


class DownloadRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=4096)
    engine: EngineType = EngineType.AUTO
    format: DownloadFormat = DownloadFormat.BEST
    quality: Optional[str] = Field(
        default=None,
        description="Optional max resolution (e.g. '1080', '720', '480') for video downloads.",
    )
    subfolder: Optional[str] = Field(
        default=None,
        max_length=128,
        description="Optional subfolder inside the downloads directory.",
    )
    expected_sha256: Optional[str] = Field(
        default=None,
        min_length=64,
        max_length=64,
        description="Optional SHA-256 checksum to verify direct downloads.",
    )
    playlist: bool = Field(
        default=False,
        description="If true, allow downloading full playlists/albums.",
    )
    subtitles: bool = Field(
        default=False,
        description="If true, download available subtitles (yt-dlp engine).",
    )


class MediaFormatOption(BaseModel):
    format_id: str
    ext: Optional[str] = None
    resolution: Optional[str] = None
    filesize: Optional[int] = None
    note: Optional[str] = None


class MediaInfo(BaseModel):
    url: str
    engine: EngineType
    title: Optional[str] = None
    uploader: Optional[str] = None
    duration: Optional[float] = None
    thumbnail: Optional[str] = None
    content_type: Optional[str] = None
    filesize: Optional[int] = None
    is_playlist: bool = False
    is_drm: bool = False
    formats: list[MediaFormatOption] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)


class DownloadJob(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:12])
    url: str
    engine: EngineType = EngineType.AUTO
    resolved_engine: Optional[EngineType] = None
    format: DownloadFormat = DownloadFormat.BEST
    quality: Optional[str] = None
    subfolder: Optional[str] = None
    expected_sha256: Optional[str] = None
    playlist: bool = False
    subtitles: bool = False
    status: JobStatus = JobStatus.QUEUED
    title: Optional[str] = None
    filename: Optional[str] = None
    filepath: Optional[str] = None
    downloaded_bytes: int = 0
    total_bytes: Optional[int] = None
    progress: float = 0.0
    speed_bps: Optional[float] = None
    eta_seconds: Optional[float] = None
    sha256: Optional[str] = None
    error: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: Optional[datetime] = None

    def touch(self) -> None:
        self.updated_at = datetime.now(timezone.utc)
