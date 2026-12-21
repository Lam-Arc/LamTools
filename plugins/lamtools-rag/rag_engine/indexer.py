"""工作区文档索引（P1 确定性路径；P3 接入 format router/VLM）。

复用 core 的 document_normalize 管线（docx/pdf/xlsx → markdown + ## Page N 分页锚点）；
纯文本（md/txt）直读。增量：sha256 指纹 + mtime；中断可重跑（断点续跑）。
"""
from __future__ import annotations

import hashlib
import logging
import os
import time
from pathlib import Path

from .chunker import split_document
from .db import connect, encode_vector, l2_normalize
from .embedder import Embedder

_logger = logging.getLogger(__name__)

TEXT_SUFFIXES = {".md", ".txt", ".markdown"}
DOC_SUFFIXES = TEXT_SUFFIXES | {".pdf", ".docx", ".xlsx"}


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _read_text(path: Path) -> str:
    for enc in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            return path.read_text(encoding=enc)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="replace")


def _normalize(path: Path, work_root: Path) -> tuple[str, str, list[str]]:
    """返回 (markdown, document_format, warnings)。复用 core 解析管线。"""
    suffix = path.suffix.lower()
    if suffix in TEXT_SUFFIXES:
        return _read_text(path), suffix.lstrip("."), []
    from lamtools_core.tool.document_normalize import normalize_document  # noqa: PLC0415

    result = normalize_document(path, workspace_root=work_root)
    if result is None:
        raise RuntimeError(f"无法解析文档: {path.name}")
    return result.markdown, result.document_format, list(result.warnings)


def _collect_files(
    work_root: Path, paths: list[str] | None, auto_roots: list[str]
) -> list[Path]:
    """Both explicit and automatic requests use resolved workspace-local paths."""
    root = work_root.resolve()
    requested = bool(paths)
    result: set[Path] = set()
    walked: set[Path] = set()

    def add_file(file_path: Path) -> None:
        resolved = file_path.resolve()
        if (
            resolved.is_relative_to(root)
            and resolved.suffix.lower() in DOC_SUFFIXES
            and resolved.is_file()
        ):
            result.add(resolved)

    for supplied in (paths or auto_roots):
        target = (root / supplied).resolve()
        if not target.is_relative_to(root):
            if requested:
                raise ValueError("路径越界（仅限工作区内）")
            continue
        if target.is_dir():
            todo = [target]
            while todo:
                directory = todo.pop().resolve()
                if directory in walked or not directory.is_relative_to(root):
                    continue
                walked.add(directory)
                for entry in directory.iterdir():
                    resolved = entry.resolve()
                    if not resolved.is_relative_to(root):
                        continue
                    if resolved.is_dir():
                        todo.append(resolved)
                    elif resolved.suffix.lower() in DOC_SUFFIXES:
                        add_file(resolved)
        elif requested:
            add_file(target)
    return sorted(result, key=lambda path: (str(path).casefold(), str(path)))


def _document_id(rel: str) -> str:
    # Case normalization on Windows matches the path identity of the indexed filesystem.
    canonical = rel.casefold() if os.name == "nt" else rel
    return "workspace:" + _sha256(canonical.encode("utf-8"))


def _file_revision(path: Path) -> tuple[int, int, int, int, int]:
    stamp = path.stat()
    return stamp.st_dev, stamp.st_ino, stamp.st_size, stamp.st_mtime_ns, stamp.st_ctime_ns


def _delete_doc(conn, doc_id: str) -> None:
    conn.execute(
        "DELETE FROM chunks_vec WHERE chunk_id IN (SELECT chunk_id FROM chunks WHERE doc_id=?)",
        (doc_id,),
    )
    conn.execute("DELETE FROM chunks WHERE doc_id=?", (doc_id,))
    conn.execute("DELETE FROM chunks_fts WHERE doc_id=?", (doc_id,))
    conn.execute("DELETE FROM extractions WHERE doc_id=?", (doc_id,))
    conn.execute("DELETE FROM documents WHERE doc_id=?", (doc_id,))


def _ingest(
    conn,
    *,
    doc_id: str,
    rel: str,
    sha: str,
    mtime: float,
    doc_format: str,
    blocks: list[dict],
    embeddings: list[bytes] | None,
    version: int,
) -> None:
    """Insert one prepared document inside the caller's write transaction."""
    pages = {block["page"] for block in blocks}
    conn.execute(
        "INSERT INTO documents(doc_id, source, path, title, sha256, mtime, document_format, "
        "pages, status, indexed_at, version) "
        "VALUES(?, 'workspace_doc', ?, ?, ?, ?, ?, ?, 'indexed', ?, ?)",
        (doc_id, rel, Path(rel).name, sha, mtime, doc_format, len(pages), time.time(), version),
    )
    for i, block in enumerate(blocks):
        cur = conn.execute(
            "INSERT INTO chunks(doc_id, source, chunk_index, page, char_offset, heading, "
            "block_type, context, tokens, emb_source) "
            "VALUES(?, 'workspace_doc', ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                doc_id,
                i,
                block["page"],
                block["char_offset"],
                block["heading"],
                block["block_type"],
                block["context"],
                block["tokens"],
                "local" if embeddings else "none",
            ),
        )
        cid = cur.lastrowid
        conn.execute(
            "INSERT INTO chunks_fts(chunk_id, doc_id, source, page, context, heading) "
            "VALUES(?, ?, 'workspace_doc', ?, ?, ?)",
            (cid, doc_id, block["page"], block["context"], block["heading"]),
        )
        if embeddings:
            conn.execute(
                "INSERT INTO chunks_vec(chunk_id, embedding) VALUES(?, ?)",
                (cid, embeddings[i]),
            )


def _retire_missing(conn, root: Path, auto_roots: list[str]) -> int:
    """Only reconcile derived rows for files proven missing in a full configured scan."""
    scan_roots = [(root / entry).resolve() for entry in auto_roots]
    if not scan_roots or any(not directory.is_relative_to(root) or not directory.is_dir() for directory in scan_roots):
        return 0
    removed = 0
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        for row in conn.execute(
            "SELECT doc_id,path FROM documents WHERE source='workspace_doc' AND path IS NOT NULL",
        ).fetchall():
            stored = Path(row["path"])
            if stored.is_absolute() or ".." in stored.parts:
                continue
            candidate = root / stored
            if not any(candidate.is_relative_to(directory) for directory in scan_roots):
                continue
            try:
                candidate.resolve(strict=True)
            except FileNotFoundError:
                # Do not delete on ACL, offline volume, unresolved symlink, or
                # a full-root rename; only a missing target under a live root.
                if candidate.is_symlink() or not any(path.is_dir() for path in scan_roots if candidate.is_relative_to(path)):
                    continue
                _delete_doc(conn, row["doc_id"])
                removed += 1
            except OSError:
                continue
    return removed


def index_documents(
    work_root: Path,
    db_path: Path,
    *,
    paths: list[str] | None = None,
    auto_roots: list[str] | None = None,
    full: bool = False,
    embedder: Embedder | None = None,
) -> dict:
    """索引工作区文档。返回统计 {added, updated, skipped, failed:[{path,error}]}。"""
    embedder = embedder or Embedder(source="local")
    stats: dict = {"added": 0, "updated": 0, "skipped": 0, "removed": 0, "failed": []}
    # resolve 先行：Windows 8.3 短路径（ADMINI~1）与完整路径混用时
    # relative_to 会误判越界——统一到完整路径再比较
    work_root = Path(work_root).resolve()
    files = _collect_files(work_root, paths, auto_roots or [])
    reconcile = full and not paths and bool(auto_roots)
    if not files and (not reconcile or not Path(db_path).is_file()):
        return stats
    conn = connect(db_path)
    try:
        for file_path in files:
            rel = str(file_path.relative_to(work_root))
            try:
                if file_path.resolve() != file_path:
                    raise RuntimeError("文件位置已改变")
                revision = _file_revision(file_path)
                digest = _sha256(file_path.read_bytes())
                doc_id = _document_id(rel)
                row = conn.execute(
                    "SELECT sha256 FROM documents WHERE source='workspace_doc' AND doc_id=?",
                    (doc_id,),
                ).fetchone()
                if row and row["sha256"] == digest and not full:
                    if _file_revision(file_path) != revision:
                        raise RuntimeError("索引期间文件已更改")
                    stats["skipped"] += 1
                    continue
                markdown, doc_format, _warnings = _normalize(file_path, work_root)
                blocks = split_document(markdown)
                vectors = embedder.embed([block["context"] for block in blocks]) if blocks else None
                if vectors is not None and len(vectors) != len(blocks):
                    raise RuntimeError("向量数量与文本分块不一致")
                embeddings = [encode_vector(l2_normalize(vec)) for vec in vectors] if vectors else None
                if file_path.resolve() != file_path or _file_revision(file_path) != revision:
                    raise RuntimeError("索引期间文件已更改")
                with conn:
                    conn.execute("BEGIN IMMEDIATE")
                    if file_path.resolve() != file_path or _file_revision(file_path) != revision:
                        raise RuntimeError("索引期间文件已更改")
                    previous = conn.execute(
                        "SELECT doc_id, sha256, version FROM documents "
                        "WHERE source='workspace_doc' AND (doc_id=? OR path=?)",
                        (doc_id, rel),
                    ).fetchall()
                    if not full and any(
                        old["doc_id"] == doc_id and old["sha256"] == digest for old in previous
                    ):
                        stats["skipped"] += 1
                        continue
                    # A legacy hash ID has exactly one recorded owner path. Only that
                    # path's row is migrated; the source files are never touched here.
                    version = max((int(old["version"] or 0) for old in previous), default=0) + 1
                    for old in previous:
                        _delete_doc(conn, old["doc_id"])
                    _ingest(
                        conn, doc_id=doc_id, rel=rel, sha=digest, mtime=revision[3] / 1e9,
                        doc_format=doc_format, blocks=blocks, embeddings=embeddings, version=version,
                    )
                stats["updated" if previous else "added"] += 1
            except Exception as exc:  # noqa: BLE001 — 单文件失败不阻断全量
                stats["failed"].append({"path": rel, "error": f"{type(exc).__name__}: {exc}"})
                _logger.warning("[rag] index failed %s: %s", rel, exc)
        if reconcile and not stats["failed"]:
            stats["removed"] = _retire_missing(conn, work_root, auto_roots or [])
    finally:
        conn.close()
    return stats
