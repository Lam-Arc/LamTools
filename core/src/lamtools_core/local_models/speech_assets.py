"""Verified, on-demand local reading packs for Windows x64. No pip or model installers."""
# user:“做一个最好的 TTS，最有情感，最快，性能最好”+(只下载校验过的语音包，正文不参与下载)。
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
from lamtools_voice import reading_engine
from lamtools_voice.reading_files import (
    Archive, Member, KOKORO, INSTALLED, _matches, components, ready, valid,
)

__all__ = ["Archive", "Member", "install", "ready", "unpack", "needed_bytes"]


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

        if spec.url.endswith((".whl", ".zip")):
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
        if spec == KOKORO:
            check_cancelled()
            reading_engine.condition(Path(scratch) / "voices.bin")
            if not valid(Path(scratch), INSTALLED):
                raise ValueError("integrity")
        check_cancelled()
        for member in spec.members:
            # Dictation may have installed and loaded the same runtime while we
            # downloaded ours. Never try to overwrite a matching in-use DLL.
            target = folder / member.filename
            if not _matches(target, member):
                (Path(scratch) / member.filename).replace(target)


def _safe_url(url: httpx.URL) -> bool:
    return (url.scheme == "https" and url.port in (None, 443) and not url.userinfo and url.host in {
        "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com",
        "files.pythonhosted.org",
    })


async def _fetch(archive: Archive, path: Path, report: Callable[[int], None]):
    async with httpx.AsyncClient(timeout=httpx.Timeout(45, connect=12), headers={"Accept-Encoding": "identity"},
                                 **httpx_client_kwargs(archive.url)) as client:
        for attempt in range(3):
            offset = path.stat().st_size if path.exists() else 0
            url = httpx.URL(archive.url)
            try:
                for _ in range(5):
                    if not _safe_url(url):
                        raise ValueError("integrity")
                    headers = {"Range": f"bytes={offset}-"} if offset else {}
                    async with client.stream("GET", url, headers=headers) as response:
                        if response.is_redirect and response.next_request:
                            url = response.next_request.url
                            continue
                        response.raise_for_status()
                        if response.status_code == 206:
                            if not response.headers.get("Content-Range", "").startswith(f"bytes {offset}-"):
                                raise ValueError("integrity")
                        else:
                            offset = 0
                        with path.open("ab" if offset else "wb") as output:
                            async for chunk in response.aiter_bytes(256 * 1024):
                                offset += len(chunk)
                                if offset > archive.size:
                                    raise ValueError("integrity")
                                output.write(chunk)
                                report(offset)
                        if offset == archive.size:
                            return
                        break
            except httpx.HTTPError:
                if attempt == 2:
                    raise
    raise ValueError("network")


def needed_bytes(root: Path):
    return sum(spec.size for spec, folder in components(root) if not valid(folder, spec, quick=True))


async def install(root: Path, progress: Callable[[str, int], None]):
    for _, folder in components(root):
        if folder.parent.is_symlink() or folder.parent.is_junction():
            raise ValueError("integrity")
    root.mkdir(parents=True, exist_ok=True)
    pending = [(KOKORO if item == INSTALLED else item, folder) for item, folder in components(root)
               if not await asyncio.to_thread(valid, folder, item)]
    total = sum(a.size for a, _ in pending)
    needed = sum(sum(m.size for m in a.members) for a, _ in pending)
    if shutil.disk_usage(root).free < needed + max((a.size for a, _ in pending), default=0) + 8_000_000:
        raise ValueError("space")
    done = 0
    for item, folder in pending:
        def report(n):
            progress("download", int(100 * (done + n) / total))

        await retrieve(root, item, folder, report, lambda: progress("verify", int(100 * (done + item.size) / total)))
        done += item.size


async def retrieve(root: Path, item: Archive, folder: Path, report, verify):
    with tempfile.TemporaryDirectory(dir=root) as scratch:
        path = Path(scratch) / "asset"
        report(0)
        await _fetch(item, path, report)
        verify()
        # Never orphan a live decompressor with a deleted staging folder.
        cancelled = threading.Event()
        job = asyncio.create_task(asyncio.to_thread(unpack, path, folder, item, cancelled))
        try:
            await asyncio.shield(job)
        except asyncio.CancelledError:
            cancelled.set()
            await asyncio.gather(job, return_exceptions=True)
            raise
