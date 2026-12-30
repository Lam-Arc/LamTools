"""Exactly pinned, optional Windows CUDA playback runtime. No training imports."""
from __future__ import annotations

import asyncio
from pathlib import Path
import secrets
import shutil
import tempfile
import threading

from lamtools_voice import sunday_trained_voice as preset

from . import speech_assets
from .download_budget import pinned_remaining
from .device import cuda_playback_device
from .speech_download import partial_file, partial_size


def compatible_release():
    spec = preset.release()
    if spec is None:
        return None, {}
    device = cuda_playback_device()
    if (device.get("capability") not in spec.capabilities
            or device.get("driver", (0, 0, 0)) < spec.minimum_driver
            or device.get("vramMiB", 0) < preset.MIN_FREE_GPU_MIB):
        return None, device
    return spec, device


def _safe(path: Path) -> Path:
    if any(node.is_symlink() or node.is_junction() for node in (path, *path.parents)):
        raise ValueError("integrity")
    return path


def ready_binary(root: Path, spec: preset.CudaPlaybackRelease) -> Path | None:
    try:
        return preset.native_binary(root, spec)
    except (OSError, ValueError):
        return None


def runtime_status(root: Path, spec: preset.CudaPlaybackRelease):
    if ready_binary(root, spec) is not None:
        return True, 0
    return False, 0 if preset.verified_archive(root, spec) else spec.archive.size


def runtime_remaining(root: Path, spec: preset.CudaPlaybackRelease, nominal_bytes: int) -> int:
    archive = getattr(spec, "archive", None)
    if not archive or nominal_bytes != archive.size:
        return nominal_bytes
    return pinned_remaining(root, archive.digest, archive.size)


async def _extract_local(archive: Path, target: Path, spec: preset.CudaPlaybackRelease):
    cancel = threading.Event()
    work = asyncio.create_task(asyncio.to_thread(speech_assets.unpack, archive, target, spec.archive, cancel))
    try:
        await asyncio.shield(work)
    except asyncio.CancelledError:
        cancel.set()
        await asyncio.gather(work, return_exceptions=True)
        raise


async def install(root: Path, spec: preset.CudaPlaybackRelease, progress, *, transfer=None):
    root = _safe(root)
    target = _safe(preset.runtime_dir(root, spec))
    if binary := await asyncio.to_thread(ready_binary, root, spec):
        return binary
    local = await asyncio.to_thread(preset.verified_archive, root, spec)
    target.parent.mkdir(parents=True, exist_ok=True)
    extracted = sum(member.size for member in spec.archive.members)
    archive = spec.archive
    download = 0 if local else archive.size - partial_size(partial_file(root, archive.digest, archive.size), archive.size)
    if shutil.disk_usage(root).free < 2 * extracted + download + 8_000_000:
        raise ValueError("space")
    with tempfile.TemporaryDirectory(prefix="verify-", dir=target.parent) as stage:
        pending = Path(stage) / "verified-runtime"
        if local:
            progress("extract", 0)
            await _extract_local(local, pending, spec)
        else:
            def report(downloaded):
                progress("runtime", min(99, 100 * downloaded // spec.archive.size))
                if transfer:
                    transfer(downloaded, spec.archive.size)

            await speech_assets.retrieve(root, spec.archive, pending, report, lambda: progress("extract", 99))
        await asyncio.to_thread(preset.native_files, pending, spec)
        if binary := await asyncio.to_thread(ready_binary, root, spec):
            return binary
        # Never delete an old package; quarantine only this exact versioned slot
        # if its file inventory no longer verifies. Other versions are untouched.
        if _safe(target).exists():
            target.rename(target.with_name(target.name + ".invalid-" + secrets.token_hex(4)))
        pending.rename(target)
        binary = await asyncio.to_thread(ready_binary, root, spec)
        if binary is None:
            raise ValueError("integrity")
        progress("runtime", 100)
        return binary
