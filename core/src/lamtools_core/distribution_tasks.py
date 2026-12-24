"""Asynchronous cancellation bridge over the existing verified distribution body."""
from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
import threading

from .distribution import download_file


def verified_asset(path: Path, sha256: str, size: int) -> bool:
    if path.is_symlink() or path.is_junction() or not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == sha256


async def fetch_distribution_asset(url: str, target: Path, sha256: str, size: int, report,
                                   *, headers=None, fallback_urls=()) -> Path:
    """Keep one verified contiguous partial. Escaping task cancellation drains the writer."""
    loop = asyncio.get_running_loop()
    stop = threading.Event()

    def check():
        if stop.is_set():
            raise InterruptedError("download cancelled")

    def progress(received, _total):
        if not stop.is_set():
            loop.call_soon_threadsafe(report, received)

    def download():
        parent = target.parent
        if parent.parent.is_symlink() or parent.parent.is_junction() or parent.is_symlink() or parent.is_junction():
            raise ValueError("integrity")
        parent.mkdir(parents=True, exist_ok=True)
        if target.is_symlink() or target.is_junction():
            raise ValueError("integrity")
        check()
        if verified_asset(target, sha256, size):
            progress(size, size)
            return target
        partial = target.with_name(target.name + ".part")
        if partial.is_symlink() or partial.is_junction():
            raise ValueError("integrity")
        if not partial.exists():
            with partial.open("xb"):
                pass
        download_file(url, partial, expected_sha256=sha256, max_bytes=size, resume_size=size,
                      cancel=check, progress=progress, headers=headers, fallback_urls=fallback_urls)
        check()
        partial.replace(target)
        return target

    worker = asyncio.create_task(asyncio.to_thread(download))
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError:
        stop.set()
        # Repeated pause/cancel/shutdown signals may arrive while the last
        # socket read is in flight. Do not cancel the to_thread waiter or let
        # another generation claim this file until its real writer exits.
        while not worker.done():
            try:
                await asyncio.shield(worker)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        await asyncio.gather(worker, return_exceptions=True)
        raise
