"""Restricted outbound HTTP for knowledge ingestion.

Only official Minecraft hosts are reachable, responses are size-capped, and
downloads can be checked against an official sha1. Retrieved content is data,
never instructions.
"""

from __future__ import annotations

import hashlib
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

ALLOWED_HOSTS = frozenset(
    {
        "piston-meta.mojang.com",
        "piston-data.mojang.com",
        "launchermeta.mojang.com",
        "launcher.mojang.com",
        "feedback.minecraft.net",
    }
)

DEFAULT_MAX_BYTES = 16 * 1024 * 1024
USER_AGENT = "MineBrain-ingestion/0.1 (+open-source knowledge ingestion)"


class FetchError(RuntimeError):
    pass


@dataclass(frozen=True)
class FetchResult:
    url: str
    body: bytes
    sha1: str


def check_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise FetchError(f"only https is allowed: {url}")
    if parsed.hostname not in ALLOWED_HOSTS:
        raise FetchError(f"host not on the ingestion allowlist: {parsed.hostname}")


def fetch(url: str, *, max_bytes: int = DEFAULT_MAX_BYTES, timeout: float = 30.0) -> FetchResult:
    check_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - allowlisted
        final = resp.geturl()
        check_url(final)  # refuse redirects off the allowlist
        chunks: list[bytes] = []
        total = 0
        while chunk := resp.read(1 << 16):
            total += len(chunk)
            if total > max_bytes:
                raise FetchError(f"response from {url} exceeds {max_bytes} bytes")
            chunks.append(chunk)
    body = b"".join(chunks)
    return FetchResult(url=url, body=body, sha1=hashlib.sha1(body).hexdigest())


def download_verified(url: str, dest: Path, *, sha1: str, size: int | None = None,
                      max_bytes: int = 256 * 1024 * 1024) -> Path:
    """Download to dest unless an identical file is already cached."""
    if dest.exists() and _sha1_file(dest) == sha1:
        return dest
    if size is not None and size > max_bytes:
        raise FetchError(f"{url} declares {size} bytes, above the {max_bytes} cap")
    result = fetch(url, max_bytes=max_bytes, timeout=300.0)
    if result.sha1 != sha1:
        raise FetchError(f"sha1 mismatch for {url}: expected {sha1}, got {result.sha1}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.write_bytes(result.body)
    tmp.replace(dest)
    return dest


def _sha1_file(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
