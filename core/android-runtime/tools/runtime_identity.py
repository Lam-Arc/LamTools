#!/usr/bin/env python3
"""Fingerprint the parts copied to /opt/sunday/app by build-runtime.sh."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import sys

SHIPPED_DIRS = ("src", "config", "skills")
EXCLUDED = {"__pycache__", "target", "node_modules", ".git"}
TEXT = {".css", ".html", ".js", ".json", ".md", ".mjs", ".ps1", ".py",
        ".rs", ".sh", ".toml", ".ts", ".txt", ".xml", ".yaml", ".yml"}


def _entries(path: Path):
    for item in path.iterdir():
        if item.name in EXCLUDED or item.suffix == ".pyc":
            continue
        if item.is_symlink() or item.is_file():
            yield item
        elif item.is_dir():
            yield from _entries(item)


def core_source_identity(root: Path) -> str:
    members = sorted((item for name in SHIPPED_DIRS for item in _entries(root / name)),
                     key=lambda item: item.relative_to(root).as_posix())
    if not (root / "src/lamtools_core/__init__.py").is_file():
        raise ValueError("the Android Core source tree is missing")
    digest = hashlib.sha256()
    digest.update(b"sunday-android-core-source-v1\0")
    for item in members:
        path = item.relative_to(root).as_posix().encode("utf-8")
        if item.is_symlink():
            data, kind = os.readlink(item).encode("utf-8"), b"link"
        else:
            data, kind = item.read_bytes(), b"file"
            if item.suffix.lower() in TEXT:
                data = data.replace(b"\r\n", b"\n")
        digest.update(kind + b"\0" + path + b"\0" + hashlib.sha256(data).digest())
    return digest.hexdigest()


if __name__ == "__main__":
    print(core_source_identity(Path(sys.argv[1])))
