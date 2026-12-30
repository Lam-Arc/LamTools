"""Markdown notes stored in a directory selected from Library."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path, PureWindowsPath
import tempfile
from threading import RLock
from typing import Any

from lamtools_core.markdown_links import parse_wikilinks

MAX_NOTE_BYTES = 2 * 1024 * 1024
MARKDOWN_SUFFIXES = {".md", ".markdown"}


def _root(path: str) -> Path:
    if not path.strip() or not Path(path).is_absolute():
        raise ValueError("请选择笔记所在的目录")
    root = Path(path).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("笔记位置必须是文件夹")
    return root


def _inside(root: Path, directory: Path, raw: str) -> Path:
    path = raw.replace("\\", "/")
    if not path or path.startswith("/") or PureWindowsPath(path).drive:
        raise ValueError("请输入笔记目录内的相对路径")
    target = (directory / path).resolve()
    if target == root or not target.is_relative_to(root):
        raise ValueError("目标必须在笔记目录内")
    return target


def _markdown_path(root: Path, path: str) -> Path:
    target = _inside(root, root, path)
    if target.suffix.casefold() not in MARKDOWN_SUFFIXES:
        raise ValueError("笔记文件必须是 Markdown")
    return target


def _read(path: Path) -> bytes:
    with path.open("rb") as handle:
        data = handle.read(MAX_NOTE_BYTES + 1)
    if len(data) > MAX_NOTE_BYTES:
        raise ValueError("笔记大于 2 MiB，请用系统编辑器打开")
    return data


def _revision(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True, slots=True)
class IndexedNote:
    stamp: tuple[int, int, int, int]
    links: list[dict[str, str]]


class MarkdownVault:
    # user:“吃掉Obsidian 和 everything 以及文件资源管理器它们的能力”+(原 Markdown 文件为唯一来源，关系索引按文件变化刷新)。
    def __init__(self) -> None:
        self._lock = RLock()
        self._root: Path | None = None
        self._index: dict[str, IndexedNote] = {}

    def absolute_note(self, directory: str, path: str) -> Path:
        return _markdown_path(_root(directory), path)

    def _refresh_index(self, root: Path, note_folders: list[str] | None = None) -> dict[str, IndexedNote]:
        old = self._index if root == self._root else {}
        index = {}
        for directory, folders, files in root.walk(follow_symlinks=False):
            if note_folders is not None and directory != root:
                note_folders.append(directory.relative_to(root).as_posix())
            folders[:] = [
                name for name in folders
                if not name.startswith(".") and not (directory / name).is_junction()
            ]
            for name in files:
                path = directory / name
                if name.startswith(".") or path.suffix.casefold() not in MARKDOWN_SUFFIXES or path.is_symlink():
                    continue
                relative = path.relative_to(root).as_posix()
                try:
                    stat = path.stat()
                    stamp = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
                    cached = old.get(relative)
                    if cached is not None and cached.stamp == stamp:
                        index[relative] = cached
                        continue
                    links = parse_wikilinks(_read(path).decode("utf-8-sig"), include_markdown_notes=True)
                except (OSError, ValueError):
                    continue
                index[relative] = IndexedNote(stamp, links)
        self._root, self._index = root, index
        return index

    def list_notes(self, directory: str, query: str = "") -> dict[str, Any]:
        root = _root(directory)
        # user:“方便整理”+(新笔记可以保存到已有的空文件夹，复用笔记索引的目录遍历)。
        folders: list[str] = []
        with self._lock:
            index = self._refresh_index(root, folders).copy()
        needle = query.strip().casefold()
        notes = []
        for path in sorted(index, key=str.casefold):
            if needle and needle not in path.casefold():
                try:
                    if needle not in _read(root / path).decode("utf-8-sig").casefold():
                        continue
                except (OSError, ValueError):
                    continue
            notes.append({"path": path, "name": Path(path).stem})
        return {"root": str(root), "notes": notes, "folders": sorted(folders, key=str.casefold)}

    def read(self, directory: str, path: str) -> dict[str, Any]:
        root = _root(directory)
        target = _markdown_path(root, path)
        path = target.relative_to(root).as_posix()
        with self._lock:
            index = self._refresh_index(root).copy()
            data = _read(target)
        content = data.decode("utf-8-sig")
        by_name: dict[str, list[str]] = {}
        for relative in index:
            by_name.setdefault(Path(relative).stem.casefold(), []).append(relative)

        def resolve(source: str, link: dict[str, str]) -> dict[str, str]:
            reference = link["target"].split("#", 1)[0].strip()
            parent = (root / source).parent
            if not reference:
                return {**link, "kind": "note", "path": source}
            candidate_names = [reference]
            if not Path(reference).suffix:
                candidate_names.extend(reference + suffix for suffix in (".md", ".markdown"))
            for base in dict.fromkeys((parent, root)):
                for name in candidate_names:
                    try:
                        absolute = _inside(root, base, name)
                    except ValueError:
                        continue
                    relative = absolute.relative_to(root).as_posix()
                    if relative in index:
                        return {**link, "kind": "note", "path": relative}
                    if absolute.suffix.casefold() not in MARKDOWN_SUFFIXES and absolute.is_file():
                        return {**link, "kind": "file", "path": str(absolute)}
            if "/" not in reference and "\\" not in reference:
                hits = by_name.get(Path(reference).stem.casefold(), [])
                if len(hits) == 1:
                    return {**link, "kind": "note", "path": hits[0]}
            return {**link, "kind": "unresolved", "path": ""}

        links = [resolve(path, link) for link in parse_wikilinks(content, include_markdown_notes=True)]
        backlinks = []
        edges = set()
        for link in links:
            if link["kind"] == "note" and link["path"] != path:
                edges.add((path, link["path"]))
        for source, indexed in index.items():
            if source == path:
                continue
            if any(resolve(source, link)["path"] == path for link in indexed.links):
                backlinks.append({"path": source, "name": Path(source).stem})
                edges.add((source, path))
        neighbors = {path, *(node for edge in edges for node in edge)}
        return {
            "path": path, "content": content, "revision": _revision(data),
            "links": links, "backlinks": sorted(backlinks, key=lambda note: note["path"].casefold()),
            "graph": {
                "revision": 1,
                "nodes": [{"id": node, "title": Path(node).stem, "kind": "note"} for node in sorted(neighbors)],
                "edges": [{"id": f"{source} → {target}", "source": source, "target": target, "type": "wikilink"}
                          for source, target in sorted(edges)],
            },
        }

    def save(self, directory: str, path: str, content: str, revision: str) -> dict[str, str]:
        root = _root(directory)
        target = _markdown_path(root, path)
        if not target.parent.is_dir():
            raise ValueError("请先在本机文件中创建笔记的上级文件夹")
        with self._lock:
            previous = _read(target) if revision else b""
            if revision and _revision(previous) != revision:
                raise ValueError("文件已被修改，请先重新打开，草稿仍可复制")
            encoding = "utf-8-sig" if previous.startswith(b"\xef\xbb\xbf") else "utf-8"
            data = content.encode(encoding)
            if len(data) > MAX_NOTE_BYTES:
                raise ValueError("笔记不能超过 2 MiB")
            fd, name = tempfile.mkstemp(prefix=".sunday-note-", suffix=".tmp", dir=target.parent)
            temporary = Path(name)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                if revision:
                    if _revision(_read(target)) != revision:
                        raise ValueError("文件已被修改，草稿未写入")
                    os.replace(temporary, target)
                else:
                    try:
                        os.link(temporary, target)
                    except FileExistsError as exc:
                        raise ValueError("此笔记已经存在") from exc
            finally:
                temporary.unlink(missing_ok=True)
        return {"path": target.relative_to(root).as_posix(), "revision": _revision(data)}
