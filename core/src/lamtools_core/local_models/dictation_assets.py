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


async def install(root: Path, pack: str, progress: Callable[[str, int], None]):
    if root.is_symlink() or root.is_junction():
        raise ValueError("integrity")
    root.mkdir(parents=True, exist_ok=True)
    options = turn_components(root) if pack == "turns" else components(root, pack)
    pending = [(item, folder) for item, folder in options
               if not await asyncio.to_thread(valid, folder, item)]
    total = sum(a.size for a, _ in pending)
    needed = sum(sum(m.size for m in a.members) for a, _ in pending)
    if shutil.disk_usage(root).free < needed + max((a.size for a, _ in pending), default=0) + 8_000_000:
        raise ValueError("space")
    done = 0
    for item, folder in pending:
        def report(n):
            progress("download", int(100 * (done + n) / total))

        with tempfile.TemporaryDirectory(dir=root) as scratch:
            path = Path(scratch) / "asset"
            report(0)
            await _fetch(item, path, report)
            progress("verify", int(100 * (done + item.size) / total))
            # Never orphan a live decompressor with a deleted staging folder.
            cancelled = threading.Event()
            job = asyncio.create_task(asyncio.to_thread(unpack, path, folder, item, cancelled))
            try:
                await asyncio.shield(job)
            except asyncio.CancelledError:
                cancelled.set()
                await asyncio.gather(job, return_exceptions=True)
                raise
        done += item.size
