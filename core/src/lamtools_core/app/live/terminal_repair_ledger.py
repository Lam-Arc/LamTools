"""Small host-local receipts for terminal writes that need repair after restart."""
from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

from lamtools_core.tool.workspace_files import atomic_write_bytes

RepairKey = tuple[str, str, str]
_logger = logging.getLogger(__name__)
_SAFE_MESSAGE = "上一轮启动未完成，已补记为失败"
_MAX_RECORDS = 128


def _digest(value) -> str:
    payload = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class TerminalRepairLedger:
    def __init__(self, data_dir: Path, core_db_path: Path):
        # Prevent one host profile from replaying an intent into another DB.
        self.root = data_dir / "runtime-terminal-repair" / _digest(str(core_db_path.resolve()))

    def _path(self, key: RepairKey) -> Path:
        return self.root / _digest(key[0]) / (_digest(key) + ".json")

    def put(self, key: RepairKey) -> None:
        target = self._path(key)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            # Raw exceptions might contain unrelated paths or request details.
            atomic_write_bytes(target, json.dumps({"v": 1, "key": key}, ensure_ascii=False).encode("utf-8"))
        except (OSError, ValueError):
            _logger.warning("Cannot persist terminal repair receipt; keeping in memory", exc_info=True)

    def for_thread(self, thread_id: str) -> dict[RepairKey, str]:
        result: dict[RepairKey, str] = {}
        directory = self.root / _digest(thread_id)
        try:
            for path in directory.glob("*.json"):
                if len(result) >= _MAX_RECORDS:
                    break
                if path.is_symlink() or not path.is_file():
                    continue
                try:
                    with path.open("rb") as stream:
                        payload = stream.read(8193)
                    if len(payload) > 8192:
                        continue
                    entry = json.loads(payload)
                    candidate = entry.get("key") if isinstance(entry, dict) and entry.get("v") == 1 else None
                    if (
                        not isinstance(candidate, list) or len(candidate) != 3
                        or any(type(value) is not str or not value or len(value) > 512 for value in candidate)
                        or candidate[0] != thread_id
                    ):
                        continue
                    key = tuple(candidate)
                    if self._path(key) == path:
                        result[key] = _SAFE_MESSAGE
                except (OSError, UnicodeError, ValueError):
                    _logger.warning("Ignoring an unreadable terminal repair receipt")
        except OSError:
            _logger.warning("Terminal repair storage is unavailable", exc_info=True)
        return result

    def discard(self, key: RepairKey) -> None:
        try:
            self._path(key).unlink(missing_ok=True)
        except OSError:
            _logger.warning("Could not remove settled terminal repair receipt", exc_info=True)


class TerminalRepairObsolete(RuntimeError):
    """The old request no longer matches a running snapshot."""


class TerminalRepairDeferred(RuntimeError):
    """Current execution still owns the record; try again after it releases."""
