"""Build private, workspace-bound search receipts from public conversation text."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from .db import connect, encode_vector, l2_normalize
from .embedder import Embedder
from .runtime_options import RagRuntime, load_runtime

_logger = logging.getLogger(__name__)
SOURCE = "session_history"
PUBLIC_FORMAT = "session_history_public_v2"
_VISIBILITY = (
    "COALESCE(json_extract(snapshot_json,'$.session.metadata.owner_plugin'),'')='' "
    "AND COALESCE(json_extract(snapshot_json,'$.session.metadata.parent_session_id'),'')='' "
    "AND COALESCE(json_extract(snapshot_json,'$.session.metadata.parent_thread_id'),'')='' "
    "AND COALESCE(json_extract(snapshot_json,'$.session.metadata.ui_surface'),'')!='auxiliary'"
)


def core_db_path() -> Path:
    env = os.environ.get("LAMTOOLS_CORE_DB")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[3] / "data" / "core.db"


def _open_source(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path.resolve(strict=True).as_uri() + "?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def _source_stamp(source: sqlite3.Connection, db_path: Path, root: Path) -> str:
    stamp = db_path.stat()
    rows = source.execute("SELECT workspace_id FROM core_workspace_identity LIMIT 2").fetchall()
    if len(rows) != 1 or not rows[0]["workspace_id"]:
        raise ValueError("无法确认来源数据库与工作区的身份")
    identity = [os.path.normcase(str(db_path.resolve())), stamp.st_dev, stamp.st_ino,
                str(rows[0]["workspace_id"]), os.path.normcase(str(root.resolve()))]
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode("utf-8")).hexdigest()


def visible_sessions(
    core_db: Path, work_root: Path, thread_ids: list[str] | None = None, *, settled_only=False,
) -> tuple[str, dict[str, str]]:
    with closing(_open_source(core_db)) as source:
        source.execute("BEGIN")
        return _source_stamp(source, core_db, work_root), _select_scope(
            source, work_root, thread_ids, settled_only=settled_only,
        )


def _select_scope(
    source: sqlite3.Connection, work_root: Path, thread_ids: list[str] | None = None,
    *, settled_only=False,
) -> dict[str, str]:
    if thread_ids == []:
        return {}
    query = (
        "SELECT thread_id, json_extract(snapshot_json,'$.session.metadata.work_root') AS root, "
        "json_extract(snapshot_json,'$.session.title') AS title, active_turn_id "
        "FROM core_thread_snapshots WHERE " + _VISIBILITY
    )
    params: tuple = ()
    if thread_ids is not None:
        query += " AND thread_id IN (" + ",".join("?" for _ in thread_ids) + ")"
        params = tuple(thread_ids)
    root = work_root.resolve()
    selected: dict[str, str] = {}
    for row in source.execute(query, params):
        try:
            row_scope = Path(row["root"]).resolve() if row["root"] else None
        except (OSError, TypeError, ValueError):
            continue
        if row_scope == root and (not settled_only or not row["active_turn_id"]):
            selected[str(row["thread_id"])] = str(row["title"] or "")
    return selected


def _body(message: dict) -> str:
    metadata = message.get("metadata")
    if isinstance(metadata, dict) and any(
        metadata.get(key) for key in ("goal_continuation", "hidden", "synthetic", "internal")
    ):
        return ""
    if message.get("role") not in ("user", "assistant") or message.get("tool_calls"):
        return ""
    content = message.get("content")
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    text: list[str] = []
    for part in content:
        if not isinstance(part, dict):
            continue
        kind = part.get("type") or part.get("kind")
        if kind in ("tool_use", "tool_call"):
            return ""
        if kind == "text" and isinstance(part.get("text"), str):
            text.append(part["text"])
    return "\n".join(text).strip()


def _parse_ts(value) -> float | None:
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def index_session(
    *,
    thread_id: str,
    work_root: Path | str,
    session_title: str = "",
    core_db: Path | None = None,
    embedder: Embedder | None = None,
    runtime: RagRuntime | None = None,
    completed_run_id: str = "",
) -> dict:
    """Replace one derived session index using an exact, scoped source revision."""
    current = {"indexed": 0, "chunks": 0, "watermark": 0}
    try:
        runtime = runtime or load_runtime(work_root)
        target = runtime.db_path
        source_path = Path(core_db or core_db_path())
        embedder = embedder or runtime.embedder
        doc_id = f"session:{thread_id}"

        def scope(connection) -> str:
            selected = _select_scope(
                connection, runtime.work_root, [thread_id], settled_only=not completed_run_id,
            )
            if thread_id not in selected:
                raise ValueError("该会话不属于当前可见工作区，或还未结束")
            if completed_run_id:
                row = connection.execute(
                    "SELECT json_extract(runtime_state_json,'$.run_id') AS run_id,"
                    "json_extract(runtime_state_json,'$.status') AS status "
                    "FROM core_runtime_sessions WHERE thread_id=?", (thread_id,),
                ).fetchone()
                if not row or row["run_id"] != completed_run_id or row["status"] != "completed":
                    raise ValueError("该会话尚未持久化本次成功结束，或已经开始新一轮")
            return selected[thread_id]

        def version(connection) -> tuple[int, int, int]:
            row = connection.execute(
                "SELECT count(*), COALESCE(max(id),0), COALESCE(max(seq),0) "
                "FROM core_history_entries WHERE thread_id=?", (thread_id,),
            ).fetchone()
            return tuple(map(int, row))

        with closing(_open_source(source_path)) as source:
            source.execute("BEGIN")
            title = scope(source) or session_title or f"会话 {thread_id[:8]}"
            stamp = _source_stamp(source, source_path, runtime.work_root)
            source_version = version(source)
            current["watermark"] = source_version[2]
            fingerprint = stamp + ":" + ":".join(map(str, source_version)) + ":" + embedder.source
            with closing(connect(target)) as index:
                previous = index.execute(
                    "SELECT sha256, document_format, title, version FROM documents "
                    "WHERE doc_id=? AND source=?", (doc_id, SOURCE),
                ).fetchone()
                existing_vectors = {}
                if previous and previous["document_format"] == PUBLIC_FORMAT and str(previous["sha256"]).startswith(stamp + ":"):
                    existing_vectors = {
                        (row["message_id"], row["context"]): bytes(row["embedding"])
                        for row in index.execute(
                            "SELECT c.message_id,c.context,v.embedding FROM chunks c "
                            "JOIN chunks_vec v ON c.chunk_id=v.chunk_id WHERE c.doc_id=? AND c.emb_source=?",
                            (doc_id, embedder.source),
                        )
                    }
                unchanged = previous and previous["sha256"] == fingerprint and previous["document_format"] == PUBLIC_FORMAT
                if unchanged and previous["title"] == title and (
                    completed_run_id or embedder.source != "local" or len(existing_vectors) == index.execute(
                        "SELECT COUNT(*) FROM chunks WHERE doc_id=?", (doc_id,),
                    ).fetchone()[0]
                ):
                    return current
            rows = source.execute(
                "SELECT seq, message_json, created_at FROM core_history_entries "
                "WHERE thread_id=? ORDER BY seq", (thread_id,),
            )
            blocks: list[dict] = []
            turn_index = 0
            for row in rows:
                message = json.loads(row["message_json"])
                if not isinstance(message, dict) or not (body := _body(message)):
                    continue
                role = message["role"]
                if role == "user":
                    turn_index += 1
                if turn_index == 0:
                    continue
                blocks.append({
                    "id": f"{thread_id}:{row['seq']}", "turn": turn_index, "role": role,
                    "text": body, "ts": _parse_ts(row["created_at"]),
                })

        # Stop must not hold any SQLite writer transaction while initializing ONNX,
        # reading the source database, or embedding a backlog.
        packs: list[bytes | None] = [existing_vectors.get((block["id"], block["text"])) for block in blocks]
        if not completed_run_id:
            # Foreground Stop hooks are searchable immediately via BM25 without
            # cold-starting a network-capable model in a short-lived subprocess.
            missing = [position for position, vector in enumerate(packs) if vector is None]
            for offset in range(0, len(missing), 32):
                positions = missing[offset:offset + 32]
                vectors = embedder.embed([blocks[position]["text"][:8192] for position in positions])
                if vectors:
                    for position, vector in zip(positions, vectors):
                        packs[position] = encode_vector(l2_normalize(vector))

        with closing(_open_source(source_path)) as source, closing(connect(target)) as index, index:
            source.execute("BEGIN")
            scope(source)
            if _source_stamp(source, source_path, runtime.work_root) != stamp or version(source) != source_version:
                return {**current, "error": "索引期间会话发生变动，保留现有索引"}
            index.execute("BEGIN IMMEDIATE")
            latest = index.execute(
                "SELECT sha256, document_format, title, version FROM documents "
                "WHERE doc_id=? AND source=?", (doc_id, SOURCE),
            ).fetchone()
            if ((tuple(latest) if latest else None) != (tuple(previous) if previous else None)):
                return {**current, "error": "已有另一份索引交付，保留该索引"}
            index.execute(
                "DELETE FROM chunks_vec WHERE chunk_id IN (SELECT chunk_id FROM chunks WHERE doc_id=?)", (doc_id,),
            )
            index.execute("DELETE FROM chunks_fts WHERE doc_id=?", (doc_id,))
            index.execute("DELETE FROM chunks WHERE doc_id=?", (doc_id,))
            index.execute(
                "INSERT INTO documents(doc_id,source,path,title,sha256,mtime,document_format,pages,status,indexed_at,version) "
                "VALUES(?,?,?,?,?,?,?,?,'indexed',?,1) ON CONFLICT(doc_id) DO UPDATE SET "
                "title=excluded.title,sha256=excluded.sha256,mtime=excluded.mtime,"
                "document_format=excluded.document_format,pages=excluded.pages,status='indexed',"
                "indexed_at=excluded.indexed_at,version=COALESCE(documents.version,0)+1",
                (doc_id, SOURCE, thread_id, title, fingerprint, current["watermark"], PUBLIC_FORMAT, len(blocks), time.time()),
            )
            for position, (block, vector) in enumerate(zip(blocks, packs)):
                cid = index.execute(
                    "INSERT INTO chunks(doc_id,source,chunk_index,turn_index,message_id,role,context,ts,tokens,emb_source) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (doc_id, SOURCE, position, block["turn"], block["id"], block["role"],
                     block["text"], block["ts"], max(1, len(block["text"]) // 2), embedder.source if vector else "none"),
                ).lastrowid
                index.execute(
                    "INSERT INTO chunks_fts(chunk_id,doc_id,source,role,context,heading) VALUES(?,?,?,?,?,'')",
                    (cid, doc_id, SOURCE, block["role"], block["text"]),
                )
                if vector:
                    index.execute("INSERT INTO chunks_vec(chunk_id,embedding) VALUES(?,?)", (cid, vector))
        return {**current, "indexed": source_version[0], "chunks": len(blocks), "embedding": embedder.stats}
    except (sqlite3.Error, OSError, RuntimeError, ValueError) as exc:
        message = str(exc) if type(exc) is ValueError and str(exc).startswith(("该会话", "无法确认", "RAG")) else type(exc).__name__
        _logger.warning("[rag:session] index refused or failed: %s", message)
        return {**current, "error": message}
