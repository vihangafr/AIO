"""URL validation (including SSRF protection) and safe filename/path helpers."""

from __future__ import annotations

import ipaddress
import re
import socket
from pathlib import Path
from urllib.parse import urlparse

ALLOWED_SCHEMES = {"http", "https"}

_UNSAFE_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WHITESPACE = re.compile(r"\s+")
_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


class UnsafeURLError(ValueError):
    """Raised when a URL fails scheme, syntax, or SSRF validation."""


def _is_disallowed_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_url(url: str, *, allow_private_ips: bool = False, resolve_dns: bool = False) -> str:
    """Validate URL syntax, scheme, and (optionally) block private/internal IP targets.

    Args:
        url: User-supplied URL string.
        allow_private_ips: When False (default), reject loopback/private/link-local hosts.
        resolve_dns: When True, resolve hostname via DNS and verify all resolved IPs.

    Returns:
        Normalized stripped URL string.
    """
    cleaned = url.strip()
    if not cleaned:
        raise UnsafeURLError("URL must not be empty.")

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise UnsafeURLError(f"Unsupported URL scheme: '{parsed.scheme}'. Only http and https are allowed.")

    hostname = parsed.hostname
    if not hostname:
        raise UnsafeURLError("URL must include a valid hostname.")

    if not allow_private_ips:
        lowered = hostname.lower().rstrip(".")
        if lowered in {"localhost", "metadata.google.internal"} or lowered.endswith(".localhost"):
            raise UnsafeURLError(f"Access to internal host '{hostname}' is blocked.")

        try:
            ip_obj = ipaddress.ip_address(hostname)
        except ValueError:
            ip_obj = None

        if ip_obj is not None and _is_disallowed_ip(ip_obj):
            raise UnsafeURLError(f"Access to private/reserved IP '{hostname}' is blocked.")

        if resolve_dns and ip_obj is None:
            try:
                infos = socket.getaddrinfo(hostname, parsed.port or 443, type=socket.SOCK_STREAM)
            except socket.gaierror as exc:
                raise UnsafeURLError(f"Could not resolve hostname '{hostname}': {exc}") from exc
            for info in infos:
                resolved_ip = ipaddress.ip_address(info[4][0])
                if _is_disallowed_ip(resolved_ip):
                    raise UnsafeURLError(
                        f"Hostname '{hostname}' resolves to blocked internal IP '{resolved_ip}'."
                    )

    return cleaned


def sanitize_filename(name: str, fallback: str = "download", max_length: int = 180) -> str:
    """Return a filesystem-safe basename without path traversal characters."""
    base = Path(name).name.strip()
    base = _UNSAFE_FILENAME_CHARS.sub("_", base)
    base = _WHITESPACE.sub(" ", base).strip(" ._")

    if not base:
        return fallback

    stem = Path(base).stem.upper()
    if stem in _WINDOWS_RESERVED:
        base = f"_{base}"

    if len(base) > max_length:
        p = Path(base)
        suffix = p.suffix[:16]
        base = f"{p.stem[: max_length - len(suffix)]}{suffix}"

    return base or fallback


def resolve_output_dir(base_dir: Path, subfolder: str | None) -> Path:
    """Safely resolve a target subdirectory inside `base_dir`, preventing path traversal."""
    base = base_dir.resolve()
    base.mkdir(parents=True, exist_ok=True)
    if not subfolder:
        return base

    parts = [sanitize_filename(part, fallback="") for part in Path(subfolder).parts if part not in ("", ".", "..", "/")]
    parts = [p for p in parts if p]
    target = (base.joinpath(*parts)).resolve() if parts else base

    try:
        target.relative_to(base)
    except ValueError as exc:
        raise ValueError("Subfolder escapes the configured download directory.") from exc

    target.mkdir(parents=True, exist_ok=True)
    return target
