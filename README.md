# AIO Downloader

A clean, modular **All-in-One Media & File Downloader** with a **CLI**, **REST API**, and **Web UI**.

Rather than scraping brittle third-party downloader websites, AIO Downloader routes URLs to established, actively maintained open-source engines:

- **`yt-dlp`** — video, audio, subtitle, and playlist downloads across **1,000+ public platforms**
- **`gallery-dl`** — image galleries and photo collections across hundreds of public sites
- **Direct HTTP/HTTPS** — async streaming file downloader with **HTTP Range resume**, retries/backoff, content-disposition filename detection, and **SHA-256 verification**

> **Note on safety & compliance:** AIO Downloader is strictly for publicly accessible or user-authorized content. It refuses DRM-protected media and blocks private/loopback IP addresses (SSRF protection) by default.

## Features

- Smart URL router that automatically selects the best engine (or lets you override it)
- Dark-mode self-contained Web UI served by FastAPI
- Background async download queue with concurrency limits, progress tracking, cancellation, and history persistence (`jobs.json`)
- Rich CLI (`aio`) for single downloads, URL inspection, batch files, and starting the server
- Built-in security: scheme validation (`http`/`https`), SSRF guard, path traversal protection, and filename sanitization
- Docker & Docker Compose ready (with `ffmpeg` for audio extraction and video merging)

## Quick Start

### 1. Install locally

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Optional: install `ffmpeg` on your system for MP3/M4A conversion and best MP4 muxing.

### 2. CLI usage

```bash
# List available engines
aio engines

# Inspect a URL without downloading
aio info "https://example.com/file.zip"

# Download a single file or video
aio download "https://example.com/video.mp4" -o ./downloads

# Download audio as MP3 (requires ffmpeg)
aio download "https://www.youtube.com/watch?v=..." --format mp3

# Batch download from a text file (one URL per line)
aio batch urls.txt -o ./downloads

# Start the Web UI & REST API
aio serve --host 127.0.0.1 --port 8000
```

### 3. Docker

```bash
docker compose up --build
```

Then open `http://localhost:8000`.

## REST API

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Health check and version |
| `GET` | `/api/engines` | List registered engines and availability |
| `GET` | `/api/probe?url=...&engine=auto` | Inspect URL metadata |
| `POST` | `/api/downloads` | Queue a new download job |
| `GET` | `/api/downloads` | List all download jobs |
| `GET` | `/api/downloads/{job_id}` | Get status/progress of a job |
| `POST` | `/api/downloads/{job_id}/cancel` | Cancel a queued or running job |
| `DELETE` | `/api/downloads/{job_id}` | Remove a job from the queue/history |
| `GET` | `/api/downloads/{job_id}/file` | Download the completed file |

## Configuration

All settings can be configured via environment variables prefixed with `AIO_`:

- `AIO_DOWNLOAD_DIR` (default: `downloads`)
- `AIO_DATA_DIR` (default: `data`)
- `AIO_MAX_CONCURRENT` (default: `3`)
- `AIO_REQUEST_TIMEOUT` (default: `60.0`)
- `AIO_MAX_FILE_SIZE_BYTES` (default: `10737418240` — 10 GiB)
- `AIO_MAX_RETRIES` (default: `3`)
- `AIO_ALLOW_PRIVATE_IPS` (default: `false`)
- `AIO_HOST` (default: `127.0.0.1`)
- `AIO_PORT` (default: `8000`)

## Adding Custom Engines

Subclass `BaseEngine` in `src/aio_downloader/engines/base.py`, implement `can_handle`, `probe`, and `download`, and register it in `EngineRouter` (`src/aio_downloader/router.py`).

## Running Tests

```bash
pytest
```

## License

MIT
