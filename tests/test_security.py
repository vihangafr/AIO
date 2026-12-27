"""Tests for URL validation, SSRF protection, and filename/path sanitization."""

from pathlib import Path

import pytest

from aio_downloader.security import UnsafeURLError, resolve_output_dir, sanitize_filename, validate_url


def test_validate_url_allows_public_https() -> None:
    assert validate_url("https://example.com/file.zip") == "https://example.com/file.zip"


def test_validate_url_blocks_non_http_schemes() -> None:
    with pytest.raises(UnsafeURLError):
        validate_url("file:///etc/passwd")
    with pytest.raises(UnsafeURLError):
        validate_url("javascript:alert(1)")


def test_validate_url_blocks_private_and_loopback() -> None:
    for blocked in (
        "http://127.0.0.1/secret",
        "http://localhost:8000/api",
        "http://10.0.0.5/internal",
        "http://192.168.1.1/admin",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/test",
    ):
        with pytest.raises(UnsafeURLError):
            validate_url(blocked)


def test_validate_url_allows_private_when_opted_in() -> None:
    assert validate_url("http://127.0.0.1:9000/file.bin", allow_private_ips=True) == "http://127.0.0.1:9000/file.bin"


def test_sanitize_filename_removes_traversal_and_unsafe_chars() -> None:
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename('my:bad*file?.mp4') == "my_bad_file_.mp4"
    assert sanitize_filename("CON.txt").startswith("_")
    assert sanitize_filename("") == "download"


def test_resolve_output_dir_prevents_escape(tmp_path: Path) -> None:
    target = resolve_output_dir(tmp_path, "../../outside/sub")
    assert target.is_relative_to(tmp_path.resolve())
