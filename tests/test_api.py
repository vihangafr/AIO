"""API endpoint tests using FastAPI TestClient and a fake engine."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from aio_downloader.api import create_app
from aio_downloader.engines.base import BaseEngine, DownloadResult
from aio_downloader.manager import DownloadManager
from aio_downloader.models import DownloadJob, EngineType, MediaInfo
from aio_downloader.router import EngineRouter


class FakeDirectEngine(BaseEngine):
    engine_type = EngineType.DIRECT
    display_name = "Fake Direct"
    description = "Test engine"

    def can_handle(self, url: str) -> bool:
        return True

    async def probe(self, url: str) -> MediaInfo:
        return MediaInfo(url=url, engine=self.engine_type, title="sample.txt", filesize=11)

    async def download(self, job: DownloadJob, output_dir: Path, on_progress=None) -> DownloadResult:
        out = output_dir / "sample.txt"
        out.write_text("hello world", encoding="utf-8")
        return DownloadResult(filepath=out, filename="sample.txt", total_bytes=11, title="sample.txt")


def test_health_engines_and_ui(tmp_path: Path) -> None:
    manager = DownloadManager(
        router=EngineRouter([FakeDirectEngine()]),
        download_dir=tmp_path / "dl",
        history_file=tmp_path / "jobs.json",
    )
    client = TestClient(create_app(manager))

    assert client.get("/api/health").status_code == 200
    assert "AIO Downloader" in client.get("/").text
    engines = client.get("/api/engines").json()
    assert len(engines) == 1
    assert engines[0]["id"] == "direct"


def test_api_blocks_ssrf_url(tmp_path: Path) -> None:
    manager = DownloadManager(
        router=EngineRouter([FakeDirectEngine()]),
        download_dir=tmp_path / "dl",
        history_file=tmp_path / "jobs.json",
    )
    client = TestClient(create_app(manager))

    resp = client.post("/api/downloads", json={"url": "http://127.0.0.1/secret"})
    assert resp.status_code == 400


def test_api_queue_and_probe(tmp_path: Path) -> None:
    manager = DownloadManager(
        router=EngineRouter([FakeDirectEngine()]),
        download_dir=tmp_path / "dl",
        history_file=tmp_path / "jobs.json",
    )
    with TestClient(create_app(manager)) as client:
        probe = client.get("/api/probe", params={"url": "https://example.com/sample.txt"})
        assert probe.status_code == 200
        assert probe.json()["title"] == "sample.txt"

        created = client.post("/api/downloads", json={"url": "https://example.com/sample.txt"})
        assert created.status_code == 201
        job_id = created.json()["id"]

        listed = client.get("/api/downloads").json()
        assert any(j["id"] == job_id for j in listed)

        deleted = client.delete(f"/api/downloads/{job_id}")
        assert deleted.status_code == 200


def test_static_assets_and_batch_retry_clear(tmp_path: Path) -> None:
    manager = DownloadManager(
        router=EngineRouter([FakeDirectEngine()]),
        download_dir=tmp_path / "dl",
        history_file=tmp_path / "jobs.json",
    )
    with TestClient(create_app(manager)) as client:
        assert client.get("/favicon.svg").status_code == 200
        assert client.get("/static/styles.css").status_code == 200
        assert client.get("/static/app.js").status_code == 200

        batch = client.post(
            "/api/downloads/batch",
            json={
                "urls": [
                    "https://example.com/a.txt",
                    "http://127.0.0.1/blocked",
                    "# comment line",
                ]
            },
        )
        assert batch.status_code == 201
        body = batch.json()
        assert len(body["queued"]) == 1
        assert len(body["errors"]) == 1

        job_id = body["queued"][0]["id"]
        retried = client.post(f"/api/downloads/{job_id}/retry")
        assert retried.status_code == 201
        assert retried.json()["id"] != job_id

        cleared = client.delete("/api/downloads")
        assert cleared.status_code == 200
        assert cleared.json()["deleted"] >= 1

