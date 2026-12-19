"""Bounded declarative desktop play surface; no evaluation or external access."""
from __future__ import annotations

import re
from threading import Lock
from time import monotonic, time
from uuid import uuid4

_lock = Lock()
_item: dict | None = None
_until = 0.
_TTL = 300
_COLOR = re.compile(r"#[0-9a-fA-F]{6}\Z")
_FIELDS = {"title", "cols", "rows", "tick_ms", "pieces"}


def _integer(value: object, lo: int, hi: int) -> int:
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError(f"需要 {lo}–{hi} 之间的整数。")
    return value


def _spec(value: object) -> dict:
    if not isinstance(value, dict) or set(value) != _FIELDS:
        raise ValueError("交互画布只接受 title、cols、rows、tick_ms、pieces。")
    title = value["title"]
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 48 or not title.isprintable():
        raise ValueError("标题需为 1–48 个可见字符。")
    cols, rows = _integer(value["cols"], 6, 16), _integer(value["rows"], 12, 24)
    tick = _integer(value["tick_ms"], 120, 1200)
    src = value["pieces"]
    if not isinstance(src, list) or not 1 <= len(src) <= 12:
        raise ValueError("提供 1–12 种方块。")
    pieces = []
    for piece in src:
        if not isinstance(piece, dict) or set(piece) != {"color", "cells"}:
            raise ValueError("方块只接受 color 和 cells。")
        color, cells = piece["color"], piece["cells"]
        if not isinstance(color, str) or not _COLOR.fullmatch(color):
            raise ValueError("颜色须为 #RRGGBB。")
        if not isinstance(cells, list) or not 1 <= len(cells) <= 8:
            raise ValueError("每个方块须含 1–8 个方格。")
        points = set()
        for point in cells:
            if not isinstance(point, list) or len(point) != 2:
                raise ValueError("每个方格使用 [x,y]。")
            points.add((_integer(point[0], 0, 4), _integer(point[1], 0, 4)))
        if len(points) != len(cells):
            raise ValueError("同一方格不能重复。")
        seen, pending = set(), [next(iter(points))]
        while pending:
            x, y = pending.pop()
            if (x, y) in seen or (x, y) not in points:
                continue
            seen.add((x, y))
            pending.extend(((x-1,y),(x+1,y),(x,y-1),(x,y+1)))
        if seen != points:
            raise ValueError("方格必须连通。")
        x0, y0 = min(x for x, _ in points), min(y for _, y in points)
        pieces.append({"color": color, "cells": [[x-x0,y-y0] for x,y in sorted(points)]})
    return {"title": title.strip(), "cols": cols, "rows": rows, "tick_ms": tick, "pieces": pieces}


def publish(interactive: object) -> dict:
    global _item, _until
    spec = _spec(interactive)
    with _lock:
        item = {"id": uuid4().hex, "expires_at": time()+_TTL}
        _item = {**item, "spec": spec}
        _until = monotonic()+_TTL
        return item


def snapshot() -> dict | None:
    global _item
    with _lock:
        if monotonic() >= _until:
            _item = None
        return _item
