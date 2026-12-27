"""Tests for smart URL routing across engines."""

from aio_downloader.models import EngineType
from aio_downloader.router import EngineRouter


def test_router_selects_direct_for_file_extensions() -> None:
    router = EngineRouter()
    assert router.resolve("https://cdn.example.com/archive.zip").engine_type == EngineType.DIRECT
    assert router.resolve("https://cdn.example.com/video.mp4").engine_type == EngineType.DIRECT
    assert router.resolve("https://cdn.example.com/paper.pdf").engine_type == EngineType.DIRECT


def test_router_selects_ytdlp_for_video_platforms() -> None:
    router = EngineRouter()
    assert router.resolve("https://www.youtube.com/watch?v=dQw4w9WgXcQ").engine_type == EngineType.YTDLP
    assert router.resolve("https://vimeo.com/123456").engine_type == EngineType.YTDLP
    assert router.resolve("https://soundcloud.com/artist/track").engine_type == EngineType.YTDLP


def test_router_selects_gallery_for_image_sites() -> None:
    router = EngineRouter()
    assert router.resolve("https://imgur.com/a/example").engine_type == EngineType.GALLERY
    assert router.resolve("https://www.deviantart.com/artist/art/work").engine_type == EngineType.GALLERY


def test_router_honors_explicit_engine_override() -> None:
    router = EngineRouter()
    assert router.resolve("https://example.com/anything", EngineType.DIRECT).engine_type == EngineType.DIRECT
    assert router.resolve("https://example.com/anything", EngineType.YTDLP).engine_type == EngineType.YTDLP
