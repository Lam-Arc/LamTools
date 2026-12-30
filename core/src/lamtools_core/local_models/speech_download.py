"""Verified resumable partials for pinned local speech downloads."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
from pathlib import Path
import re
from typing import Protocol

import httpx


USER_CANCEL_SPEECH_DOWNLOAD = "sunday-explicit-download-cancel"

_AssetSpec = dict[str, str | int | None]
_Report = Callable[[int], None]
_Transfer = Callable[[_Report], Awaitable[Path]]


class SpeechTransferManager(Protocol):
    async def transfer(self, spec: _AssetSpec, run: _Transfer, on_progress: _Report | None = None) -> Path: ...
    async def cancel(self, spec: _AssetSpec) -> None: ...


_speech_transfer: ContextVar[SpeechTransferManager | None] = ContextVar("speech_transfer", default=None)


@contextmanager
def managed_speech_scope(manager: SpeechTransferManager | None):
    """Scope one trusted desktop's adapter; detached install tasks inherit it."""
    token = _speech_transfer.set(manager)
    try:
        yield
    finally:
        _speech_transfer.reset(token)


def speech_transfer_enabled() -> bool:
    return _speech_transfer.get() is not None


async def transfer_speech_asset(
    *, kind: str, title: str, path: Path, digest: str, size: int | None, max_bytes: int,
    run: _Transfer, report: _Report, cancelled: Callable[[], bool] | None = None,
) -> Path:
    """Let the existing download center own the same verified transport, when present."""
    manager = _speech_transfer.get()
    if manager is None:  # Source QA and apps without the bundled Download Center.
        return await run(report)
    spec: _AssetSpec = {
        "source": "speech", "kind": kind, "key": f"{path.name}:{digest}", "title": title,
        "destination": str(path.absolute()), "sha256": digest, "expected_bytes": size,
        "max_bytes": max_bytes,
    }
    # Keep the manager's in-flight reserve alive long enough to fence an
    # explicit stop; simply detaching a waiter must not cancel the row.
    waiter = asyncio.create_task(manager.transfer(spec, run, on_progress=report))
    try:
        if cancelled is not None:
            while not waiter.done():
                await asyncio.wait({waiter}, timeout=.15)
                if not waiter.done() and cancelled():
                    await manager.cancel(spec)
                    raise InterruptedError
        return await asyncio.shield(waiter)
    except asyncio.CancelledError as exc:
        if exc.args == (USER_CANCEL_SPEECH_DOWNLOAD,):
            await manager.cancel(spec)
        raise
    finally:
        if not waiter.done():
            waiter.cancel()
            await asyncio.gather(waiter, return_exceptions=True)



def partial_file(root: Path, digest: str, size: int) -> Path:
    """Only downloads with exactly the same expected bytes share a partial."""
    if not re.fullmatch(r"[a-f0-9]{64}", digest) or type(size) is not int or size <= 0:
        raise ValueError("integrity")
    area = root / "download-parts-v1"
    path = area / f"{digest}-{size}.part"
    if any(p.is_symlink() or p.is_junction() for p in (path, area, root, *root.parents)):
        raise ValueError("integrity")
    area.mkdir(parents=True, exist_ok=True)
    return path


def partial_size(path: Path, size: int) -> int:
    if path.is_symlink() or path.is_junction() or (path.exists() and not path.is_file()):
        raise ValueError("integrity")
    n = path.stat().st_size if path.is_file() else 0
    return n if n <= size else 0


def _digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


async def fetch_pinned(
    client: httpx.AsyncClient, origin: str, path: Path, size: int, digest: str,
    allowed, report, *, chunk_size: int = 256 * 1024,
):
    """Return only a complete SHA-checked partial; transient failures retain bytes.

    A bad Content-Range cannot append. A legitimate 200 to a range request
    replaces the prefix rather than appending. Sources may change only for
    the same pinned digest, and a corrupt retained prefix gets one clean try.
    """
    restarted = False
    for attempt in range(3):
        offset = partial_size(path, size)
        if path.is_file() and path.stat().st_size > size:
            path.unlink()
        if offset == size:
            if await asyncio.to_thread(_digest, path) == digest:
                report(size)
                return
            path.unlink()
            offset, restarted = 0, True
        report(offset)
        used_prefix = bool(offset)
        url = httpx.URL(origin)
        try:
            for _ in range(5):
                if not allowed(url):
                    raise ValueError("integrity")
                headers = {"Accept-Encoding": "identity"}
                if offset:
                    headers["Range"] = f"bytes={offset}-"
                client.cookies.clear()
                async with client.stream("GET", url, headers=headers) as response:
                    if response.is_redirect and response.next_request:
                        url = response.next_request.url
                        continue
                    response.raise_for_status()
                    if response.status_code == 206:
                        if not offset or response.headers.get("Content-Range") != f"bytes {offset}-{size - 1}/{size}":
                            raise ValueError("integrity")
                    elif response.status_code == 200 and "Content-Range" not in response.headers:
                        offset, used_prefix = 0, False
                    else:
                        raise ValueError("integrity")
                    length = response.headers.get("Content-Length")
                    if ((length is not None and length != str(size - offset))
                            or response.headers.get("Content-Encoding", "identity").lower() != "identity"):
                        raise ValueError("integrity")
                    with path.open("ab" if offset else "wb") as output:
                        report(offset)
                        async for block in response.aiter_bytes(chunk_size):
                            if offset + len(block) > size:
                                raise ValueError("integrity")
                            output.write(block)
                            offset += len(block)
                            report(offset)
                    break
            else:
                raise ValueError("integrity")

            if offset != size:
                continue
            if await asyncio.to_thread(_digest, path) == digest:
                return
            path.unlink()
            if not used_prefix or restarted:
                raise ValueError("integrity")
            restarted = True
        except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
            if attempt == 2:
                raise ValueError("network") from None
        except httpx.HTTPStatusError as error:
            if error.response.status_code == 416 and used_prefix and not restarted:
                path.unlink(missing_ok=True)
                restarted = True
            elif attempt == 2 or error.response.status_code not in (408, 429, 500, 502, 503, 504):
                raise ValueError("network") from None
    raise ValueError("network")
