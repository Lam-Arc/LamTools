"""Fixed, host-owned IPC for native desktop capabilities."""
from __future__ import annotations
import asyncio
import json
import os
import struct
from dataclasses import dataclass
from typing import Any

NATIVE_OPERATIONS = {
    "library.transfer.status": "library",
    "library.transfer.pairing_ticket": "library",
    "library.transfer.send": "library",
    "library.transfer.retry": "library",
    "library.transfer.cancel": "library",
}
MAX_FRAME = 1024 * 1024


@dataclass(frozen=True)
class NativeCapabilityBridge:
    port: int
    token: str

    @classmethod
    def from_env(cls):
        raw = os.environ.pop("SUNDAY_NATIVE_CAPABILITY_PORT", "")
        token = os.environ.pop("SUNDAY_NATIVE_CAPABILITY_TOKEN", "")
        if raw.isdigit() and 0 < int(raw) < 65536 and len(token) == 64:
            return cls(int(raw), token)
        return None

    async def call(self, operation: str, body: dict[str, Any]) -> dict:
        if operation not in NATIVE_OPERATIONS:
            raise ValueError("Unknown native capability")
        payload = json.dumps({"token": self.token, "operation": operation, "body": body},
                             ensure_ascii=False).encode("utf-8")
        if len(payload) > MAX_FRAME:
            raise ValueError("Native request too large")
        # The real desktop owner waits up to 30s on cold transport startup and
        # 5s for a requested renewal; account for an already-running startup too.
        timeout = 75 if operation == "library.transfer.pairing_ticket" else 15
        async with asyncio.timeout(timeout):
            r, w = await asyncio.open_connection("127.0.0.1", self.port)
            try:
                w.write(struct.pack("!I", len(payload)) + payload)
                await w.drain()
                (size,) = struct.unpack("!I", await r.readexactly(4))
                if not 0 < size <= MAX_FRAME:
                    raise ValueError("Invalid native response")
                response = json.loads(await r.readexactly(size))
                if response.get("error"):
                    raise ValueError(str(response["error"]))
                if not isinstance(response.get("result"), dict):
                    raise ValueError("Invalid native result")
                return response["result"]
            finally:
                w.close()
                await w.wait_closed()
