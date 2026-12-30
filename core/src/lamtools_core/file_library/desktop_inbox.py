"""(只导入本机宿主登记的收件，不接受前端指定本机文件)。"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .http import ReceiveImport


def _local_file(path: Path) -> os.stat_result:
    if not path.is_absolute() or ".." in path.parts or path.drive.startswith("\\\\"):
        raise ValueError("收件路径无效")
    for part in reversed((path, *path.parents)):
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("接收文件夹和文件不能是链接")
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("收件不是文件")
    return info


def desktop_source(item: ReceiveImport) -> Path:
    app_data = os.environ.get("APPDATA")
    key = item.desktop_key
    if not app_data or not key or not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("无效的电脑收件回执")
    marker = Path(app_data) / "Sunday" / "p2p" / "inbox-imports-v1" / key
    _local_file(marker)
    with marker.open("rb") as stream:
        raw = stream.read(131073)
    if len(raw) > 131072 or hashlib.sha256(raw).hexdigest() != key:
        raise ValueError("电脑收件回执已损坏")
    entry = json.loads(raw)
    if not isinstance(entry, dict) or not isinstance(entry.get("path"), str) or (
        entry.get("id"), entry.get("peer"), entry.get("name"), entry.get("size")
    ) != (item.receipt_id, item.from_peer, item.name, item.size):
        raise ValueError("电脑收件回执与传输不符")
    source = Path(entry["path"])
    info = _local_file(source)
    if source.name != item.name or info.st_size != item.size or info.st_mtime_ns != entry.get("mtime_ns"):
        raise ValueError("原收件已变更；请让对方重新发送")
    return source
