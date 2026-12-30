"""Verified, on-demand CPU dictation packs for Windows x64. No pip or model installers."""
# user:“最优秀本地轻量语音识别功能”+(中文包与中英包共用运行库，用户选择后才联网，音频不参与下载)。
from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
import shutil
import tarfile
import tempfile
import threading
import zipfile

import httpx

from lamtools_core.config.network import httpx_client_kwargs
from .speech_download import fetch_pinned, partial_file, partial_size, transfer_speech_asset
from .download_budget import pinned_installed, pinned_remaining
from lamtools_voice.dictation_files import Archive, Member, PACKS, _matches, components, ready, turn_components, turn_ready, valid


def unpack(path: Path, folder: Path, spec: Archive, cancelled: threading.Event | None = None):
    def check_cancelled():
        if cancelled and cancelled.is_set():
            raise asyncio.CancelledError

    check_cancelled()
    # Never extract paths from an archive. Verify the container, then each
    # individual file, and publish only complete files by atomic rename.
    if not _matches(path, spec) or folder.is_symlink() or folder.is_junction():
        raise ValueError("integrity")
    folder.mkdir(parents=True, exist_ok=True)
    members = {m.name: m for m in spec.members}
    with tempfile.TemporaryDirectory(dir=folder) as scratch:
        def copy(member, source):
            target = Path(scratch) / member.filename
            with source, target.open("xb") as output:
                while chunk := source.read(256 * 1024):
                    check_cancelled()
                    output.write(chunk)
            if not _matches(target, member):
                raise ValueError("integrity")

        if spec.url.endswith(".onnx") and len(spec.members) == 1:
            copy(spec.members[0], path.open("rb"))
        elif spec.url.endswith(".whl"):
            with zipfile.ZipFile(path) as archive:
                for m in spec.members:
                    copy(m, archive.open(m.name))
        else:
            with tarfile.open(path, "r|bz2", bufsize=256 * 1024) as archive:
                for entry in archive:
                    check_cancelled()
                    name = entry.name.removeprefix("./")
                    if name in members and entry.isfile():
                        copy(members[name], archive.extractfile(entry))
        if not valid(Path(scratch), spec):
            raise ValueError("integrity")
        check_cancelled()
        for member in spec.members:
            # Another session may just have installed this shared DLL, and
            # Windows cannot replace it while a recognizer has it mapped.
            target = folder / member.filename
            if not _matches(target, member):
                (Path(scratch) / member.filename).replace(target)


def _safe_url(url: httpx.URL) -> bool:
    return (url.scheme == "https" and url.port in (None, 443) and not url.userinfo and url.host in {
        "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com",
        "files.pythonhosted.org",
    })


async def _fetch(archive: Archive, path: Path, report: Callable[[int], None]):
    async def run(count):
        async with httpx.AsyncClient(timeout=httpx.Timeout(45, connect=12), headers={"Accept-Encoding": "identity"},
                                     **httpx_client_kwargs(archive.url)) as client:
            await fetch_pinned(client, archive.url, path, archive.size, archive.digest, _safe_url, count)
        return path

    await transfer_speech_asset(kind="dictation-pack", title=Path(httpx.URL(archive.url).path).name,
                                path=path, digest=archive.digest, size=archive.size,
                                max_bytes=archive.size, run=run, report=report)


def verified_installed(folder: Path, spec: Archive) -> bool:
    return all(pinned_installed(folder / m.filename, m.digest, m.size) for m in spec.members)


def remaining_bytes(root: Path, components) -> int:
    return sum(pinned_remaining(root, item.digest, item.size) for item, folder in components
               if not verified_installed(folder, item))


async def install(root: Path, pack: str, progress: Callable[[str, int], None], *, transfer=None):
    if root.is_symlink() or root.is_junction():
        raise ValueError("integrity")
    if pack == "turns" and await asyncio.to_thread(turn_ready, root):
        return
    root.mkdir(parents=True, exist_ok=True)
    options = turn_components(root) if pack == "turns" else components(root, pack)
    pending = [(item, folder) for item, folder in options
               if not await asyncio.to_thread(valid, folder, item)]
    total = sum(a.size for a, _ in pending)
    if transfer:
        transfer(0, total)
    needed = sum(sum(m.size for m in a.members) for a, _ in pending)
    if shutil.disk_usage(root).free < needed + max((a.size - partial_size(partial_file(root, a.digest, a.size), a.size)
                                                   for a, _ in pending), default=0) + 8_000_000:
        raise ValueError("space")
    done = 0
    for item, folder in pending:
        def report(n):
            progress("download", int(100 * (done + n) / total))
            if transfer:
                transfer(done + n, total)

        path = partial_file(root, item.digest, item.size)
        report(partial_size(path, item.size))
        await _fetch(item, path, report)
        progress("extract", int(100 * (done + item.size) / total))
        # Never orphan a live decompressor with a deleted staging folder.
        cancelled = threading.Event()
        job = asyncio.create_task(asyncio.to_thread(unpack, path, folder, item, cancelled))
        try:
            await asyncio.shield(job)
        except asyncio.CancelledError:
            cancelled.set()
            await asyncio.gather(job, return_exceptions=True)
            raise
        path.unlink(missing_ok=True)
        done += item.size
