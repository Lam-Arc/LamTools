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
        self.history = history
        if history is not None:
            try:
                history.mkdir(parents=True, exist_ok=True)
                files = sorted(history.glob("*.json"), key=lambda f: f.stat().st_mtime)
            except OSError:
                _logger.warning("WAV history directory unavailable")
                files = []
            for file in files:
                try:
                    row = json.loads(file.read_text(encoding="utf-8"))
                    if row.get("id") != file.stem or not isinstance(row.get("status"), str):
                        continue
                    if row["status"] in {"queued", "running"}:
                        row["status"] = "interrupted"
                        row["error"] = "core_restarted"
                    self.jobs[row["id"]] = row
                    self._save(row)
                except (OSError, ValueError, TypeError):
                    _logger.warning("Could not read WAV job history")

    def _save(self, row):
        if self.history is not None:
            atomic_write_text(self.history / (row["id"] + ".json"),
                              json.dumps(row, ensure_ascii=False, separators=(",", ":")))

    async def reader(self, request: dict[str, Any]):
        return await self.desktop({"action": "read_aloud", "request": request})

    def submit(self, value: WavRequest) -> dict[str, Any]:
        destination = Path(value.path)
        if not destination.is_absolute() or destination.suffix.lower() != ".wav":
            raise ValueError("An absolute .wav destination is required")
        if not destination.parent.is_dir():
            raise ValueError("Destination directory does not exist")
        if destination.exists() or any(
            row["path"] == str(destination) and row["status"] in {"queued", "running"}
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

    async def cancel(self, job_id: str) -> dict[str, Any]:
        row = self.jobs[job_id]
        task = self.tasks.get(job_id)
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if row["status"] == "queued":
                row["status"] = "cancelled"
            self._save(row)
        return dict(row)

    async def close(self):
        for job_id in list(self.tasks):
            await self.cancel(job_id)

    async def _run(self, row: dict, request: WavRequest, destination: Path):
        async with self._export_lock:
            await self._generate(row, request, destination)

    async def _generate(self, row: dict, request: WavRequest, destination: Path):
        job_id = row["id"]
        partial = destination.with_name(f".sunday-tts-{job_id}.partial")
        row["status"] = "running"
        owned_partial = False
        try:
            self._save(row)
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
            self._save(row)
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
                        output.writeframesraw(pcm)
                        row["bytes"] = size + 44
                        row["durationSeconds"] = size/(RATE*2)
                        if not reply.get("continues"):
                            row["completedClauses"] += 1
                            self._save(row)
                        if reply.get("finished"):
                            if row["completedClauses"] != total:
                                raise WavIssue("incomplete_export")
                            break
                        seq += 1
                raw.flush()
                os.fsync(raw.fileno())
            # Publish exclusively, without destroying an existing destination.
            # Windows rename fails if the destination exists. On POSIX, a hard
            # link provides the same atomic no-overwrite guarantee.
            if os.name == "nt":
                os.rename(partial, destination)
                owned_partial = False
            else:
                os.link(partial, destination)
            row["status"] = "complete"
        except asyncio.CancelledError:
            row["status"] = "cancelled"
            raise
        except Exception as exc:
            row["status"] = "failed"
            row["error"] = str(exc)
        finally:
            try:
                self._save(row)
            except OSError:
                _logger.warning("Could not save WAV job state")
            if owned_partial:
                try:
                    partial.unlink(missing_ok=True)
                except OSError:
                    pass
            try:
                await self.reader({"kind": "stop", "id": job_id})
            except Exception:
                pass
