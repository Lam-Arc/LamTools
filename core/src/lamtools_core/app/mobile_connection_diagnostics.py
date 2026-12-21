"""Bounded, local storage for redacted mobile connection history."""

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from starlette.concurrency import run_in_threadpool


class ConnectionEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: int = Field(gt=0, le=2**53 - 1)
    at: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z$")
    event: Literal["state", "socket_error", "socket_closed", "frame_receive_failed", "wire_message_failed"]
    route: Literal["lan", "direct", "relay"] | None = None
    state: Literal["disconnected", "connecting", "connected", "reconnecting", "failed"] | None = None
    close_code: int | None = Field(default=None, ge=0, le=65535)
    close_was_clean: bool | None = None
    error_kind: Literal["aborted", "timeout", "network", "protocol", "unknown"] | None = None

    @field_validator("at", mode="before")
    @classmethod
    def native_timestamp(cls, value: object) -> object:
        # user:“同步”+(原生客户端提交毫秒时间戳，电脑以原有 UTC 格式落盘)。
        if type(value) is int and 0 <= value < 253402300799000:
            return datetime.fromtimestamp(value / 1000, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        return value


class ConnectionBatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    stream: str = Field(pattern=r"^[a-f0-9]{32}$")
    entries: list[ConnectionEntry] = Field(max_length=50)


MAX_REQUEST_BYTES = 16 * 1024
MAX_ENTRIES_PER_STREAM = 500
MAX_STREAMS = 32


def create_mobile_diagnostics_router(data_dir: Path) -> APIRouter:
    router = APIRouter()
    root = data_dir / "mobile-connection-diagnostics"
    lock = Lock()

    def store(batch: ConnectionBatch) -> int:
        path = root / f"{batch.stream}.json"
        with lock:
            try:
                stored = json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                stored = {"cursor": 0, "entries": []}
            cursor = stored["cursor"]
            entries = [entry.model_dump(exclude_none=True) for entry in batch.entries if entry.id > cursor]
            if not entries:
                return cursor

            cursor = entries[-1]["id"]
            history = (stored["entries"] + entries)[-MAX_ENTRIES_PER_STREAM:]
            root.mkdir(parents=True, exist_ok=True)
            # user:“让连接上自动在电脑端更新手机端日志，能做到吗？方便排查”+(确认前原子保存，重连重发时按序号去重)。
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, delete=False) as pending:
                temporary = Path(pending.name)
                try:
                    json.dump({"cursor": cursor, "entries": history}, pending, indent=2)
                    pending.close()
                    os.replace(temporary, path)
                finally:
                    pending.close()
                    temporary.unlink(missing_ok=True)
            others = sorted((file for file in root.glob("*.json") if file != path), key=lambda file: file.stat().st_mtime, reverse=True)
            for expired in others[MAX_STREAMS - 1:]:
                expired.unlink(missing_ok=True)
            return cursor

    @router.post("/diagnostics/mobile-connection")
    async def update_mobile_diagnostics(request: Request) -> dict[str, int]:
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_REQUEST_BYTES:
                raise HTTPException(413, "Mobile diagnostics batch is too large")
            body.extend(chunk)
        try:
            batch = ConnectionBatch.model_validate_json(body)
        except ValidationError:
            raise HTTPException(422, "Invalid mobile diagnostics batch") from None
        if any(left.id >= right.id for left, right in zip(batch.entries, batch.entries[1:])):
            raise HTTPException(422, "Mobile diagnostics entries must be ordered")
        return {"cursor": await run_in_threadpool(store, batch)}

    return router
