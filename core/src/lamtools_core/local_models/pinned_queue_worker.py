"""Pinned HTTP body adapter; the controller owns all task IDs and states."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Callable

from .speech_download import fetch_pinned


@dataclass(frozen=True)
class ClaimedPinnedTransfer:
    gid: str
    generation: int
    origin: str
    partial: Path
    destination: Path
    size: int
    sha256: str


@dataclass(frozen=True)
class PinnedBody:
    origin: str
    partial: Path
    destination: Path
    size: int
    sha256: str


async def publish_pinned_body(job: ClaimedPinnedTransfer | PinnedBody, client_factory, allowed,
                              progress: Callable[[int], None], stamp=None, *,
                              replace_managed: bool = False) -> tuple[Path, object | None]:
    """Run one existing Download Center lease; no queue or progress store here.

    The owner cancels this coroutine on Pause/Cancel and revokes its lease.
    A view can detach from the owning task without cancelling this worker.
    """
    job.destination.parent.mkdir(parents=True, exist_ok=True)
    job.partial.parent.mkdir(parents=True, exist_ok=True)
    async with client_factory() as client:
        await fetch_pinned(client, job.origin, job.partial, job.size, job.sha256, allowed, progress)

    # No await between the validated file observation and publication. The
    # caller already chose its original verified-replacement policy.
    before = stamp(job.partial) if stamp is not None else None
    if replace_managed:
        job.partial.replace(job.destination)
    elif os.name == "nt":
        job.partial.rename(job.destination)
    else:
        os.link(job.partial, job.destination)  # publication refuses overwrite
        job.partial.unlink()
    after = stamp(job.destination) if stamp is not None else None
    if before is None or after is None or before[:-1] != after[:-1]:
        after = None
    return job.destination, after
