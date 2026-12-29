"""One-file WAV export over the existing Reader pull protocol."""
from __future__ import annotations

import asyncio
import base64
import os
import json
import logging
import uuid
import wave
from pathlib import Path
from typing import Any, Awaitable, Callable

from pydantic import BaseModel, ConfigDict, Field
from ..async_tasks import finish_on_cancel
from ..config.root import atomic_write_text

RATE = 24000
_logger = logging.getLogger(__name__)


class WavRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=32768)
    voice: str = Field(min_length=1)
    path: str = Field(min_length=1)
    style: str = "auto"
    rate: float = Field(default=1, ge=.7, le=1.5)
    paragraph_pause_ms: int = Field(default=1000, ge=0, le=3000)


class WavIssue(ValueError):
    pass


class WavJobs:
    def __init__(self, desktop: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]], *, history: Path | None = None):
        self.desktop = desktop
        self.jobs: dict[str, dict[str, Any]] = {}
        self.tasks: dict[str, asyncio.Task] = {}
        self._export_lock = asyncio.Lock()
        self._closing = False
        self._finalizing: set[str] = set()
        self.history = history
        if history is not None:
            try:
                history.mkdir(parents=True, exist_ok=True)
                entries = []
                for file in history.glob("*.json"):
                    try:
                        entries.append((file.stat().st_mtime, file))
                    except OSError:
                        _logger.warning("Could not stat WAV job history")
                files = [file for _, file in sorted(entries)]
            except OSError:
                _logger.warning("WAV history directory unavailable")
                files = []
            for file in files:
                try:
                    row = json.loads(file.read_text(encoding="utf-8"))
                    if not isinstance(row, dict) or row.get("id") != file.stem or not isinstance(row.get("status"), str):
                        _logger.warning("Invalid WAV job history record")
                        continue
                    interrupted = row["status"] in {"queued", "running"}
                    if interrupted:
                        row["status"] = "interrupted"
                        row["error"] = "core_restarted"
                    self.jobs[row["id"]] = row
                    # Terminal records are immutable on startup. Writing them
                    # all back is unnecessary disk I/O and destroys their order.
                    if interrupted:
                        self._save(row)
                except (OSError, ValueError, TypeError):
                    _logger.warning("Could not read WAV job history")

    def _save(self, row):
        if self.history is not None:
            atomic_write_text(self.history / (row["id"] + ".json"),
                              json.dumps(row, ensure_ascii=False, separators=(",", ":")))

    async def _disk(self, operation, *args):
        # An in-flight write must finish before cancellation closes/unlinks
        # its file. Shield only the short disk operation, never synthesis.
        return await finish_on_cancel(asyncio.to_thread(operation, *args), name="wav-disk")

    async def _persist(self, row):
        if self.history is not None:
            await self._disk(self._save, dict(row))

    async def reader(self, request: dict[str, Any]):
        return await self.desktop({"action": "read_aloud", "request": request})

    def submit(self, value: WavRequest) -> dict[str, Any]:
        if self._closing:
            raise ValueError("WAV export service is shutting down")
        destination = Path(value.path)
        if not destination.is_absolute() or destination.suffix.lower() != ".wav":
            raise ValueError("An absolute .wav destination is required")
        if not destination.parent.is_dir():
            raise ValueError("Destination directory does not exist")
        destination_identity = destination.parent.resolve() / destination.name
        if destination.exists() or any(
            row["status"] in {"queued", "running"}
            and (Path(row["path"]).parent.resolve() / Path(row["path"]).name) == destination_identity
            for row in self.jobs.values()
        ):
            raise FileExistsError("Destination WAV already exists or is being generated")
        job_id = uuid.uuid4().hex
        row = {"id": job_id, "status": "queued", "path": str(destination),
               "voice": value.voice, "characters": len(value.text), "bytes": 0,
               "durationSeconds": 0.0, "completedClauses": 0, "totalClauses": None}
        self._save(row)
        self.jobs[job_id] = row
        task = asyncio.create_task(self._run(row, value, destination))
        self.tasks[job_id] = task
        task.add_done_callback(lambda _: self.tasks.pop(job_id, None))
        return dict(row)

    def get(self, job_id: str) -> dict[str, Any]:
        return dict(self.jobs[job_id])

    def list(self) -> list[dict[str, Any]]:
        return [dict(row) for row in reversed(self.jobs.values())]

    def _request_cancel(self, job_id: str, task: asyncio.Task) -> None:
        # A repeated cancel must not interrupt the Reader stop in _generate's
        # finally block, including when shutdown races a user cancellation.
        if (not task.done() and not task.cancelling()
                and job_id not in self._finalizing
                and self.jobs[job_id]["status"] in {"queued", "running"}):
            task.cancel()

    async def _settle_cancelled(self, tasks: list[tuple[str, asyncio.Task]]) -> None:
        await asyncio.gather(*(task for _, task in tasks), return_exceptions=True)
        for job_id, _ in tasks:
            row = self.jobs[job_id]
            # A task cancelled before entering _generate never reaches its
            # finally block, so settle the queued record here.
            if row["status"] == "queued":
                row["status"] = "cancelled"
                try:
                    self._save(row)
                except OSError:
                    _logger.warning("Could not save cancelled WAV job state")

    async def cancel(self, job_id: str) -> dict[str, Any]:
        row = self.jobs[job_id]
        task = self.tasks.get(job_id)
        if task is not None:
            self._request_cancel(job_id, task)
            # The HTTP caller can disconnect while cleanup is still running.
            await finish_on_cancel(self._settle_cancelled([(job_id, task)]),
                                   name=f"wav-cancel:{job_id}")
        return dict(row)

    async def close(self):
        self._closing = True
        tasks = list(self.tasks.items())
        # Cancel every waiter before the active export releases the lock.
        for job_id, task in tasks:
            self._request_cancel(job_id, task)
        await finish_on_cancel(self._settle_cancelled(tasks), name="wav-close")

    async def _run(self, row: dict, request: WavRequest, destination: Path):
        async with self._export_lock:
            await self._generate(row, request, destination)

    async def _generate(self, row: dict, request: WavRequest, destination: Path):
        job_id = row["id"]
        partial = destination.with_name(f".sunday-tts-{job_id}.partial")
        row["status"] = "running"
        owned_partial = False
        terminal = {"status": "failed"}
        try:
            await self._persist(row)
            start = await self.reader({"kind": "export_start", "id": job_id,
                                       "text": request.text, "voice": request.voice,
                                       "style": request.style, "rate": request.rate, "offset": 0,
                                       "paragraph_pause_ms": request.paragraph_pause_ms})
            if start.get("issue"):
                raise WavIssue(str(start["issue"]))
            total = start.get("total")
            if start.get("busy") is not False or type(total) is not int or total <= 0:
                raise WavIssue("invalid_reader_start")
            row["totalClauses"] = total
            await self._persist(row)
            with partial.open("xb") as raw:
                owned_partial = True
                with wave.open(raw, "wb") as output:
                    output.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
                    seq = 0
                    size = 0
                    while True:
                        reply = await self.reader({"kind": "next", "id": job_id, "seq": seq})
                        if reply.get("issue"):
                            raise WavIssue(str(reply["issue"]))
                        if reply.get("busy"):
                            await asyncio.sleep(.04)
                            continue
                        if reply.get("sampleRate") != RATE:
                            raise WavIssue("invalid_sample_rate")
                        encoded = reply.get("pcm")
                        if not isinstance(encoded, str) or len(encoded) > ((RATE*2*45+2)//3)*4:
                            raise WavIssue("invalid_pcm")
                        pcm = base64.b64decode(encoded, validate=True)
                        if not pcm or len(pcm) % 2 or len(pcm) > RATE*2*45:
                            raise WavIssue("invalid_pcm")
                        size += len(pcm)
                        if size > 2**32 - 37:
                            raise WavIssue("wav_size_limit")
                        await self._disk(output.writeframesraw, pcm)
                        row["bytes"] = size + 44
                        row["durationSeconds"] = size/(RATE*2)
                        if not reply.get("continues"):
                            row["completedClauses"] += 1
                            await self._persist(row)
                        if reply.get("finished"):
                            if row["completedClauses"] != total:
                                raise WavIssue("incomplete_export")
                            break
                        seq += 1
                def flush():
                    raw.flush()
                    os.fsync(raw.fileno())

                await self._disk(flush)
            # Publish exclusively, without destroying an existing destination.
            # Windows rename fails if the destination exists. On POSIX, a hard
            # link provides the same atomic no-overwrite guarantee.
            if os.name == "nt":
                os.rename(partial, destination)
                owned_partial = False
            else:
                os.link(partial, destination)
            terminal = {"status": "complete"}
        except asyncio.CancelledError:
            terminal = {"status": "cancelled"}
            raise
        except Exception as exc:
            terminal = {"status": "failed", "error": str(exc)}
        finally:
            # Do not expose a terminal receipt before its history is saved.
            # Publication has already committed (or failed); later cancel
            # requests may join cleanup but cannot change that result.
            self._finalizing.add(job_id)
            try:
                await self._persist({**row, **terminal})
            except OSError:
                _logger.warning("Could not save WAV job state")
            finally:
                row.update(terminal)
                self._finalizing.discard(job_id)
            if owned_partial:
                try:
                    partial.unlink(missing_ok=True)
                except OSError:
                    pass
            try:
                await self.reader({"kind": "stop", "id": job_id})
            except Exception:
                pass
