"""Portable, pinned inference components. No shell installers, PATH writes or user-script URLs."""
# (点击后才取组件。校验发布包并仅使用包内程序，不在用户电脑全局安装。)
from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path, PureWindowsPath
import shutil
from typing import Callable
import zipfile
import httpx

from lamtools_core.distribution import asset_client
from .managed_assets import TransferCall
from .file_verification import open_verification_read
from .speech_download import partial_file
from .pinned_queue_worker import PinnedBody, publish_pinned_body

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


def archive_present(path: Path, size: int) -> bool:
    # aria2 may preallocate the final file to its full size while still downloading.
    try:
        return (path.is_file() and not path.is_symlink() and path.stat().st_size == size
                and not path.with_name(path.name + ".aria2").exists())
    except OSError:
        return False


def _valid(path: Path, checksum: str) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    with open_verification_read(path) as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == checksum


def unpack(archive: Path, destination: Path, checksum: str) -> None:
    with open_verification_read(archive) as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != checksum:
            raise ValueError("组件校验未通过，请重试。")
        with zipfile.ZipFile(stream) as package:
            for member in package.infolist():
                path = PureWindowsPath(member.filename)
                if path.anchor or ".." in path.parts or ":" in member.filename or "\\" in member.filename:
                    raise ValueError("组件包内的路径无效。")
            # The archive cache and OS temporary directory can be on different volumes.
            location = next(parent for parent in (destination, *destination.parents) if parent.is_dir())
            required = sum(member.file_size for member in package.infolist())
            free = shutil.disk_usage(location).free
            if free < required:
                raise ValueError(f"运行组件临时解压目录空间不足（需要 {required / 2**20:.1f} MiB，可用 {free / 2**20:.1f} MiB）。请释放系统临时目录所在磁盘空间。")
            package.extractall(destination)


async def get_archive(cache: Path, backend: str, progress: Callable[[int], None], *,
                      cached_only: bool = False, transfer: TransferCall | None = None,
                      manager=None, on_task=None) -> Path:
    url, digest, total = ARCHIVES[backend]
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / url.rsplit("/", 1)[1]
    if archive_present(archive, total) and await asyncio.to_thread(_valid, archive, digest):
        return archive
    if cached_only:
        raise ValueError("运行组件缺失或校验未通过，请重新检查计划。")
    if shutil.disk_usage(cache).free < total * 5:
        raise ValueError("安装运行组件的磁盘空间不足。")
    if manager is None:
        raise ValueError("统一下载服务未就绪。")
    spec = {"source":"model","kind":"component","title":archive.name,"key":backend,
            "destination":str(archive.absolute()),"storage":str(cache.absolute()),"sha256":digest,
            "expected_bytes":total,"max_bytes":total}
    await manager.transfer(spec, component_body(cache,backend), on_progress=lambda n: progress(min(99,n*100//total)),
                           on_task=on_task)
    if not archive_present(archive, total) or not await asyncio.to_thread(_valid, archive, digest):
        raise ValueError("运行组件校验未通过，请在「下载」重新检查。")
    progress(100)
    return archive


def component_body(cache: Path, backend: str):
    url, digest, total = ARCHIVES[backend]
    def allowed(target):
        return (target.scheme == "https" and target.port in (None,443) and not target.userinfo
                and target.host in ("github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"))

    async def run(report):
        archive = cache / url.rsplit("/",1)[1]
        part = partial_file(cache,digest,total)
        result,_ = await publish_pinned_body(
            PinnedBody(url,part,archive,total,digest), lambda: asset_client(timeout=httpx.Timeout(45,connect=12)), allowed, report,
            replace_managed=True)
        return result
    return run


def resolve_component_task(row):
    recipe = row.get("recipe") or {}
    key = recipe.get("key")
    if key not in ARCHIVES:
        return None
    url,digest,size = ARCHIVES[key]
    try:
        storage = Path(recipe["storage"])
        expected = storage / url.rsplit("/",1)[1]
        if (storage.is_absolute() and expected == Path(row["directory"])/row["filename"]
                and row.get("sha256")==digest and row.get("expected_bytes")==size):
            return component_body(storage,key)
    except (KeyError,TypeError,ValueError):
        pass
    return None
