"""Ordered live transcript records with append-only background persistence."""
# user:“落盘项不能被二次修改，以及整段结束信号”+
# (确认文字先发布，稍后按轮追加同一份记录；不保存音频或可变草稿。)
from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
import re
from typing import BinaryIO


def _create_append_only(path, flags):
    return os.open(path, flags | os.O_EXCL, mode=0o600)


class TranscriptJournal:
    def __init__(self, directory: Path, session: str):
        if not re.fullmatch(r"[a-f0-9]{32}", session):
            raise ValueError("invalid")
        self.directory = directory
        self.session = session
        self._next = 0
        self._file: BinaryIO | None = None
        self._closed = False

    def append(self, events: list[dict]) -> list[dict]:
        if not events:
            return []
        if self._closed:
            raise OSError("transcript journal is closed")
        records = [{**event, "session": self.session, "seq": self._next + i}
                   for i, event in enumerate(events)]
        batch = "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n"
                        for r in records).encode("utf-8")
        create = self._file is None
        if create:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            if self.directory.is_symlink() or self.directory.is_junction():
                raise OSError("transcript directory is not local to its profile")
            self._file = open(self.directory / (self.session + ".jsonl"), "ab",
                              buffering=0, opener=_create_append_only)
        try:
            if self._file.write(batch) != len(batch):
                raise OSError("short transcript write")
            os.fsync(self._file.fileno())
            # Windows fsync uses FlushFileBuffers on this file. In portable
            # tests also sync the Unix directory entry on the first write.
            if create and os.name == "posix":
                fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        except OSError:
            # Never reopen a failed capture. A reader may ignore a final
            # unterminated line after abrupt shutdown; older lines are untouched.
            self.close()
            raise
        self._next += len(records)
        return records

    def close(self):
        self._closed = True
        if self._file is not None:
            f, self._file = self._file, None
            f.close()


class BackgroundTranscript:
    """Publish stable records now; durably append complete turns in order."""

    def __init__(self, directory: Path, session: str):
        self.file = TranscriptJournal(directory, session)
        self.session = session
        self.seq = 0
        self.pending: list[dict] = []
        self.ready: list[dict] = []
        self.task: asyncio.Task[str | None] | None = None
        self.closing = False
        self.issue: str | None = None

    def publish(self, events: list[dict]) -> list[dict]:
        rows = [{**event, "session": self.session, "seq": self.seq + i}
                for i, event in enumerate(events)]
        self.seq += len(rows)
        if not self.issue and not self.closing:
            for row in rows:
                self.pending.append(row)
                if row["kind"] == "stt_turn_end":
                    self.ready.extend(self.pending)
                    self.pending.clear()
            if self.ready:
                self._start()
        return rows

    def finish(self) -> asyncio.Task[str | None]:
        self.closing = True
        self.ready.extend(self.pending)
        self.pending.clear()
        return self._start()

    def _start(self) -> asyncio.Task[str | None]:
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._write())
        return self.task

    async def _write(self) -> str | None:
        try:
            while self.ready and not self.issue:
                rows, self.ready = self.ready, []
                await asyncio.to_thread(self.file.append, rows)
        except OSError:
            self._failed()
        finally:
            if self.closing or self.issue:
                try:
                    await asyncio.to_thread(self.file.close)
                except OSError:
                    self._failed()
        return self.issue

    def _failed(self) -> None:
        if not self.issue:
            logging.getLogger(__name__).warning("Speech transcript write failed; recognition continues.")
        self.issue = "transcript_disk"
        self.pending.clear()
        self.ready.clear()
