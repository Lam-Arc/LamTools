"""Find duplicate candidates inside one directory and its descendants."""

from collections import defaultdict
import hashlib
from pathlib import Path


def find_duplicate_groups(directory: str, method: str) -> list[tuple[str, list[str]]]:
    # user:“那你就去完成”+(给定范围内先按轻量属性找候选，只有完整校验才标为内容相同)。
    root = Path(directory)
    if not root.is_absolute() or not root.is_dir():
        raise ValueError("请先打开要检查的文件夹")
    if method not in {"name", "size", "content"}:
        raise ValueError("未知的重复文件检查方式")

    candidates: dict[str, list[tuple[Path, tuple[int, int, int]]]] = defaultdict(list)
    for folder, subfolders, names in root.walk(follow_symlinks=False):
        subfolders[:] = [name for name in subfolders if not name.startswith(".") and not (folder / name).is_junction()]
        for name in names:
            path = folder / name
            if path.is_symlink() or not path.is_file():
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            key = name.casefold() if method == "name" else str(stat.st_size)
            candidates[key].append((path, (stat.st_size, stat.st_mtime_ns, stat.st_ino)))

    groups = []
    for key, rows in candidates.items():
        if len(rows) < 2:
            continue
        if method != "content":
            groups.append((key, [str(path) for path, _ in rows]))
            continue
        by_hash: dict[str, list[str]] = defaultdict(list)
        for path, before in rows:
            try:
                with path.open("rb") as handle:
                    digest = hashlib.file_digest(handle, "sha256").hexdigest()
                after = path.stat()
            except OSError:
                continue
            if before == (after.st_size, after.st_mtime_ns, after.st_ino):
                by_hash[digest].append(str(path))
        groups.extend((fingerprint, paths) for fingerprint, paths in by_hash.items() if len(paths) > 1)
    return [(key, sorted(paths, key=str.casefold)) for key, paths in sorted(groups)]
