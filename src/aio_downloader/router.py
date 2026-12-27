"""Smart URL router selecting the best engine for any given URL."""

from __future__ import annotations

from aio_downloader.engines import BaseEngine, DirectHTTPEngine, GalleryDLEngine, YtDlpEngine
from aio_downloader.models import EngineType


class EngineRouter:
    """Registry that routes URLs to an appropriate downloader engine."""

    def __init__(self, engines: list[BaseEngine] | None = None) -> None:
        self._engines: list[BaseEngine] = engines or [
            YtDlpEngine(),
            GalleryDLEngine(),
            DirectHTTPEngine(),
        ]
        self._by_type: dict[EngineType, BaseEngine] = {e.engine_type: e for e in self._engines}

    def list_engines(self) -> list[dict[str, object]]:
        return [
            {
                "id": engine.engine_type.value,
                "name": engine.display_name,
                "description": engine.description,
                "available": engine.is_available(),
            }
            for engine in self._engines
        ]

    def get(self, engine_type: EngineType) -> BaseEngine:
        if engine_type not in self._by_type:
            raise ValueError(f"Unknown engine type: {engine_type}")
        return self._by_type[engine_type]

    def resolve(self, url: str, preferred: EngineType = EngineType.AUTO) -> BaseEngine:
        if preferred != EngineType.AUTO:
            return self.get(preferred)

        # Direct file extension check first so .mp4/.zip/.pdf CDN links stream directly
        direct = self._by_type.get(EngineType.DIRECT)
        if direct and direct.can_handle(url):
            return direct

        for engine in self._engines:
            if engine.engine_type == EngineType.DIRECT:
                continue
            if engine.can_handle(url):
                return engine

        # Fallback: yt-dlp handles 1,000+ unknown domains; otherwise direct HTTP
        ytdlp = self._by_type.get(EngineType.YTDLP)
        if ytdlp and ytdlp.is_available():
            return ytdlp
        if direct:
            return direct
        return self._engines[0]
