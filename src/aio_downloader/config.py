"""Application configuration backed by environment variables."""

from __future__ import annotations

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for AIO Downloader."""

    model_config = SettingsConfigDict(env_prefix="AIO_", env_file=".env", extra="ignore")

    download_dir: Path = Path("downloads")
    data_dir: Path = Path("data")
    max_concurrent: int = 3
    request_timeout: float = 60.0
    max_file_size_bytes: int = 10 * 1024 * 1024 * 1024  # 10 GiB
    chunk_size: int = 1024 * 64  # 64 KiB
    max_retries: int = 3
    user_agent: str = "AIO-Downloader/1.0 (+https://github.com/vihangafr/AIO)"
    allow_private_ips: bool = False  # SSRF protection enabled by default
    host: str = "127.0.0.1"
    port: int = 8000

    def ensure_dirs(self) -> None:
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)


settings = Settings()
