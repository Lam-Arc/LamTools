"""Portable, pinned inference components. No shell installers, PATH writes or user-script URLs."""
# (点击后才取组件。校验发布包并仅使用包内程序，不在用户电脑全局安装。)
from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path, PureWindowsPath
import shutil
import tempfile
from typing import Callable
import zipfile

import httpx

from lamtools_core.config.network import httpx_client_kwargs

_LLAMA = "https://github.com/ggml-org/llama.cpp/releases/download/b13171/llama-b13171-bin-win-"
ARCHIVES = {
    "strata": ("https://github.com/Niko1221/Strata/releases/download/v0.2.30/strata-control-0.1.79-windows-x86_64.zip",
               "4030f65db047f78a5eb07c308122b5744243692dd8a9a1df17ef3735d90ea4a5", 63_715_634),
    # Tide ships the forked executable, not NVIDIA's libraries. On a fresh
    # installation fetch the pinned original redist package and select DLLs
    # by its hashes; never launch the downloaded engine for this route.
    "tide_cuda": ("https://github.com/Niko1221/Strata/releases/download/v0.2.30/strata-q4-lite-0.1.79-windows-x86_64-cuda-cuda13.tar.gz",
                  "b0c3e95ac45bc3dd25aa7139e426fb53cc9fbbe9b3ca7d05f73c95d927d90425", 756_392_366),
    "cpu": (_LLAMA + "cpu-x64.zip", "5d91f747a77f5418ba825ec7f6b7a51c31fdbada720a51ad6ba3c3982525fbef", 25_741_203),
    "vulkan": (_LLAMA + "vulkan-x64.zip", "71436f810fce3195ce5f90603184cc14da31f5401c60d1624ef8c723ff74a0cd", 39_010_051),
}


def _valid(path: Path, checksum: str) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == checksum


def unpack(archive: Path, destination: Path, checksum: str) -> None:
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != checksum:
            raise ValueError("组件校验未通过，请重试。")
        with zipfile.ZipFile(stream) as package:
            for member in package.infolist():
                path = PureWindowsPath(member.filename)
                if path.anchor or ".." in path.parts or ":" in member.filename or "\\" in member.filename:
                    raise ValueError("组件包内的路径无效。")
            package.extractall(destination)


async def get_archive(cache: Path, backend: str, progress: Callable[[int], None], *, cached_only: bool = False) -> Path:
    url, digest, total = ARCHIVES[backend]
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / url.rsplit("/", 1)[1]
    if await asyncio.to_thread(_valid, archive, digest):
        return archive
    # (若显示无需下载，发现缓存损坏也不能擅自联网替换。)
    if cached_only:
        raise ValueError("本机运行组件校验未通过，请检查组件缓存。")
    if shutil.disk_usage(cache).free < total * 5:
        raise ValueError("安装组件的磁盘空间不足。")
    with tempfile.NamedTemporaryFile(dir=cache, suffix=".part", delete=False) as f:
        part = Path(f.name)
    try:
        for attempt in range(3):
            attempt_url = url
            try:
                async with httpx.AsyncClient(timeout=httpx.Timeout(35, connect=12),
                                             **httpx_client_kwargs(url)) as client:
                    for _ in range(5):
                        async with client.stream("GET", attempt_url) as reply:
                            if reply.is_redirect and reply.next_request:
                                next_url = reply.next_request.url
                                if (next_url.scheme != "https" or next_url.host not in (
                                        "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com")
                                        or next_url.username or next_url.password):
                                    raise ValueError("组件下载地址不受信任。")
                                attempt_url = str(next_url)
                                continue
                            reply.raise_for_status()
                            hasher = hashlib.sha256()
                            received = 0
                            with part.open("wb") as output:
                                async for chunk in reply.aiter_bytes(256 * 1024):
                                    received += len(chunk)
                                    if received > total:
                                        raise ValueError("组件包大小不正确。")
                                    output.write(chunk)
                                    hasher.update(chunk)
                                    progress(min(100, received * 100 // total))
                            if received != total or hasher.hexdigest() != digest:
                                raise ValueError("组件校验未通过，请重试。")
                            part.replace(archive)
                            return archive
                raise ValueError("组件下载重定向过多。")
            except httpx.TransportError:
                if attempt == 2:
                    raise
            except httpx.HTTPStatusError as exc:
                code = exc.response.status_code
                if attempt == 2 or (code not in (408, 429) and not 500 <= code < 600):
                    raise
            await asyncio.sleep(1 + attempt)
    finally:
        part.unlink(missing_ok=True)
