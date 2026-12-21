"""lamtools-rag 工具 handler（plugin-dev-guide §3 契约）。

- rag_index / rag_search / rag_read：P1 已实现（工作区文档，确定性路径）
- rag_search_sessions：P2（会话历史索引）
- submit_answer：答案闸门，规则层 P1 先行（校验对象 = 最近检索命中缓存；
  P4 改为会话内真实命中集 + 可选 LLM 层）
"""
from __future__ import annotations

import asyncio
import hashlib
import math
import sqlite3
import threading
import time
from collections import OrderedDict
from pathlib import Path

from lamtools_core.tool import ToolResult

from . import indexer, retriever
from .citation import check_citations
from .db import connect
from .runtime_options import RagRuntime, load_runtime
from .session_indexer import PUBLIC_FORMAT, core_db_path, visible_sessions

_EVIDENCE: OrderedDict[tuple[str, str, str], tuple[float, dict[str, tuple]]] = OrderedDict()
_EVIDENCE_LOCK = threading.Lock()
_EVIDENCE_TTL = 30 * 60
_EVIDENCE_MAX_TURNS = 64
_EVIDENCE_MAX_HITS = 200


def _evidence_scope(db_path: Path) -> tuple[str, str, str] | None:
    from lamtools_core.llm.forensics import runtime_context

    runtime = runtime_context.get() or {}
    session_id = str(runtime.get("session_id") or "").strip()
    run_id = str(runtime.get("run_id") or "").strip()
    if not session_id or not run_id:
        return None
    return str(db_path.resolve()), session_id, run_id


def _evidence_identity(hit) -> tuple:
    return (
        int(hit["chunk_id"]), hit["doc_id"], hit["source"], hit["doc_version"],
        hit["page"], hit["message_id"],
        hashlib.sha256(str(hit["context"] or "").encode("utf-8")).hexdigest(),
    )


def _purge_evidence(now: float) -> None:
    while _EVIDENCE:
        _, (expiry, _) = next(iter(_EVIDENCE.items()))
        if expiry > now and len(_EVIDENCE) <= _EVIDENCE_MAX_TURNS:
            break
        _EVIDENCE.popitem(last=False)


def _remember_evidence(db_path: Path, hits: list[dict]) -> None:
    scope = _evidence_scope(db_path)
    if scope is None or not hits:
        return
    with _EVIDENCE_LOCK:
        now = time.monotonic()
        _purge_evidence(now)
        _, evidence = _EVIDENCE.pop(scope, (0.0, {}))
        for hit in hits:
            identity = _evidence_identity(hit)
            evidence_id = hashlib.sha256(repr(identity).encode("utf-8")).hexdigest()[:24]
            evidence.pop(evidence_id, None)
            evidence[evidence_id] = identity
            hit["evidence_id"] = evidence_id
        while len(evidence) > _EVIDENCE_MAX_HITS:
            evidence.pop(next(iter(evidence)))
        _EVIDENCE[scope] = (now + _EVIDENCE_TTL, evidence)
        _purge_evidence(now)


def _current_evidence(runtime: RagRuntime) -> list[dict]:
    db_path = runtime.db_path
    scope = _evidence_scope(db_path)
    if scope is None:
        return []
    with _EVIDENCE_LOCK:
        _purge_evidence(time.monotonic())
        snapshot = dict(_EVIDENCE.get(scope, (0.0, {}))[1])
    if not snapshot or not db_path.is_file():
        return []
    chunk_ids = sorted({identity[0] for identity in snapshot.values()})
    conn = connect(db_path, initialize=False)
    try:
        holders = ",".join("?" for _ in chunk_ids)
        rows = conn.execute(
            f"SELECT c.*, d.version AS doc_version, d.sha256 AS owner, d.path AS path, "
            f"d.document_format, d.title FROM chunks c "
            f"JOIN documents d ON d.doc_id=c.doc_id WHERE c.chunk_id IN ({holders})",
            chunk_ids,
        ).fetchall()
    finally:
        conn.close()
    accepted = _visible_hits(runtime, [dict(row) for row in rows])
    current = {_evidence_identity(row): row for row in accepted}
    return [
        {**current[identity], "evidence_id": evidence_id}
        for evidence_id, identity in snapshot.items() if identity in current
    ]


def _runtime(call) -> RagRuntime:
    meta = call.metadata or {}
    work_root = meta.get("work_root")
    if not work_root:
        raise ValueError("RAG 缺少工作区")
    return load_runtime(work_root, meta.get("data_dir"))


def _ok(call, content: str, metadata: dict | None = None) -> ToolResult:
    return ToolResult(
        call_id=call.id, name=call.name, status="ok", content=content, metadata=metadata or {}
    )


def _fail(call, error: str) -> ToolResult:
    return ToolResult(call_id=call.id, name=call.name, status="failed", error=error)


def _fmt_doc_hit(h: dict, idx: int) -> str:
    head = h.get("heading") or ""
    return (
        f"[{idx}] doc_id={h['doc_id']} 页{h.get('page') or '?'} evidence={h.get('evidence_id') or '?'}"
        + (f" [{head}]" if head else "")
        + f" (score={h.get('score', 0):.2f})\n{h.get('snippet', '')}"
    )


def _fmt_session_hit(h: dict, idx: int) -> str:
    role = h.get("role") or "?"
    title = str(h.get("title") or "").strip()
    head = f"会话「{title}」" if title else "会话消息"
    return (
        f"[{idx}] {head} role={role} msg={h.get('message_id')} evidence={h.get('evidence_id') or '?'}"
        + f" turn={h.get('turn_index')}"
        + f" (score={h.get('score', 0):.2f})\n{h.get('snippet', '')}"
    )


async def rag_index(call) -> ToolResult:
    runtime = _runtime(call)
    work_root = runtime.work_root
    args = call.arguments or {}
    paths = [str(p) for p in (args.get("paths") or [])]
    full = bool(args.get("full"))
    roots = list(runtime.auto_roots)
    if not paths and not roots:
        return _fail(
            call,
            "未指定 paths 且配置 autoRoots 为空：请提供工作区相对路径，"
            "或先在插件配置中设置 autoRoots 白名单",
        )
    if not paths:
        # 缺省 autoRoots 目录不存在时给出明确引导（而非静默空索引）
        missing = [r for r in roots if not (work_root / r).is_dir()]
        if len(missing) == len(roots):
            return _fail(
                call,
                f"自动索引目录不存在：{missing[0]}（工作区相对路径）。"
                "请将待索引文档放入该目录，或在插件配置 autoRoots 指定其他目录",
            )
    stats = await asyncio.to_thread(
        indexer.index_documents,
        work_root,
        runtime.db_path,
        paths=paths,
        auto_roots=roots,
        full=full,
        embedder=runtime.embedder,
    )
    n_failed = len(stats["failed"])
    content = (
        f"索引完成：新增 {stats['added']}，更新 {stats['updated']}，跳过 {stats['skipped']}"
        + (f"，移除 {stats['removed']} 条已失踪的索引" if stats["removed"] else "")
        + (f"，失败 {n_failed} 个（详见 metadata）" if n_failed else "")
    )
    metadata = {"stats": stats}
    if n_failed:
        metadata["failed"] = stats["failed"]
    return ToolResult(
        call_id=call.id,
        name=call.name,
        status="ok" if not n_failed else "failed",
        content=content,
        error="" if not n_failed else f"{n_failed} 个文件索引失败",
        metadata=metadata,
    )


async def rag_search(call) -> ToolResult:
    runtime = _runtime(call)
    args = call.arguments or {}
    query = str(args.get("query") or "").strip()
    if not query:
        return _fail(call, "query 不能为空")
    top = _normal_top(args.get("top"))
    scope = args.get("scope") or "docs"
    if scope not in ("docs", "artifact"):
        return _fail(call, "scope 无效")
    filters = args.get("filters") or {}
    if not isinstance(filters, dict):
        return _fail(call, "filters 必须为对象")
    page = filters.get("page")
    document_format = filters.get("document_format")
    if page is not None and (type(page) is not int or not 1 <= page <= 2**31 - 1):
        return _fail(call, "page 无效")
    if document_format is not None and (
        not isinstance(document_format, str) or document_format.lower() not in {"md", "txt", "markdown", "pdf", "docx", "xlsx"}
    ):
        return _fail(call, "document_format 无效")
    filters = {"page": page, "document_format": document_format.lower() if document_format else None}
    if scope == "artifact" and any(value is not None for value in filters.values()):
        return _fail(call, "附件索引不支持文档页和格式筛选")
    source = "workspace_doc" if scope == "docs" else "artifact"
    hits = await asyncio.to_thread(
        retriever.search, runtime.db_path, query, source=source, top=top,
        filters=filters, embedder=runtime.embedder,
    )
    hits = await asyncio.to_thread(_visible_hits, runtime, hits)
    _remember_evidence(runtime.db_path, hits)
    if not hits:
        return _ok(
            call,
            "无命中。可能原因：索引未建立（请 rag_index 建立）或检索词与文档措辞差异过大。",
            {"hits": []},
        )
    lines = [_fmt_doc_hit(h, i + 1) for i, h in enumerate(hits)]
    meta_hits = [
        {k: h.get(k) for k in ("doc_id", "page", "heading", "score", "snippet", "evidence_id")}
        for h in hits
    ]
    return _ok(call, "\n".join(lines), {"hits": meta_hits, "query": query, "scope": scope})


_RAG_READ_MAX_CHARS = 12000


def _current_workspace_doc(runtime: RagRuntime, hit: dict) -> bool:
    if not str(hit.get("doc_id") or "").startswith("workspace:") or not hit.get("path"):
        return False
    try:
        target = (runtime.work_root / hit["path"]).resolve(strict=True)
        return target.is_relative_to(runtime.work_root) and target.is_file()
    except (OSError, ValueError):
        return False


def _visible_hits(runtime: RagRuntime, hits: list[dict]) -> list[dict]:
    session_ids = list({h["path"] for h in hits if h["source"] == "session_history" and h.get("path")})
    owned: dict[str, str] = {}
    stamp = ""
    if session_ids:
        try:
            stamp, owned = visible_sessions(core_db_path(), runtime.work_root, session_ids)
        except (OSError, RuntimeError, ValueError, sqlite3.Error):
            pass
    return [
        hit for hit in hits
        if (hit["source"] == "artifact")
        or (hit["source"] == "workspace_doc" and _current_workspace_doc(runtime, hit))
        or (
            hit["source"] == "session_history" and hit.get("path") in owned
            and hit.get("document_format") == PUBLIC_FORMAT and stamp
            and str(hit.get("owner") or "").startswith(stamp + ":")
        )
    ]


def _read_page(runtime: RagRuntime, doc_id: str, page: int | None) -> tuple[int, str, bool] | None:
    if not runtime.db_path.is_file():
        return None
    conn = connect(runtime.db_path, initialize=False)
    try:
        conn.execute("BEGIN")
        target = conn.execute(
            "SELECT doc_id, source, path FROM documents WHERE doc_id=? AND source IN ('workspace_doc','artifact')",
            (doc_id,),
        ).fetchone()
        if target is None or not _visible_hits(runtime, [dict(target)]):
            return None
        if page is None:
            row = conn.execute(
                "SELECT page FROM chunks WHERE doc_id=? AND source=? AND page IS NOT NULL "
                "ORDER BY chunk_index LIMIT 1", (doc_id, target["source"]),
            ).fetchone()
            if row is None:
                return None
            page = int(row[0])
        rows = conn.execute(
            "SELECT substr(context, 1, ?) AS text, length(context) AS size "
            "FROM chunks WHERE doc_id=? AND page=? AND source=? ORDER BY chunk_index, chunk_id",
            (_RAG_READ_MAX_CHARS + 1, doc_id, page, target["source"]),
        )
        output: list[str] = []
        remaining = _RAG_READ_MAX_CHARS
        truncated = False
        for row in rows:
            separator = "\n\n" if output else ""
            remaining -= len(separator)
            if remaining <= 0:
                truncated = True
                break
            output.append(separator + row["text"][:remaining])
            if int(row["size"]) > remaining:
                truncated = True
                break
            remaining -= int(row["size"])
        return (page, "".join(output), truncated) if output else None
    finally:
        conn.close()


async def rag_read(call) -> ToolResult:
    runtime = _runtime(call)
    args = call.arguments or {}
    doc_id = str(args.get("doc_id") or "").strip()
    raw_page = args.get("page")
    if not doc_id:
        return _fail(call, "doc_id 不能为空（取 rag_search 命中返回的 doc_id）")
    if raw_page is not None and (type(raw_page) is not int or not 1 <= raw_page <= (2**31 - 1)):
        return _fail(call, "page 必须为正整数")
    result = await asyncio.to_thread(_read_page, runtime, doc_id, raw_page)
    if result is None:
        return _fail(call, f"未找到 doc_id={doc_id} 页{raw_page}（确认来自 rag_search 命中）")
    page, content, truncated = result
    if truncated:
        content += "\n\n[页内容超出单次读取上限，已截断]"
    return _ok(call, f"# {doc_id} 页{page}\n\n{content}", {"page": page, "truncated": truncated})


def _normal_top(raw) -> int:
    return min(max(raw, 1), 50) if type(raw) is int else 10


def _session_filters(raw) -> dict:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("filters 必须为对象")
    allowed = {}
    session_id = raw.get("session_id")
    role = raw.get("role")
    timerange = raw.get("time_range")
    if session_id is not None and (not isinstance(session_id, str) or not session_id.strip() or len(session_id) > 128):
        raise ValueError("session_id 无效")
    if role is not None and role not in ("user", "assistant"):
        raise ValueError("role 无效")
    if timerange is not None and (
        not isinstance(timerange, (list, tuple)) or len(timerange) != 2
        or any(type(item) not in (float, int) or abs(item) > 1e15 or not math.isfinite(item) for item in timerange)
        or timerange[0] > timerange[1]
    ):
        raise ValueError("time_range 必须是 [开始时间, 结束时间]")
    if session_id is not None:
        allowed["session_id"] = session_id.strip()
    if role is not None:
        allowed["role"] = role
    if timerange is not None:
        allowed["time_range"] = timerange
    return allowed


def _search_sessions_sync(runtime: RagRuntime, query: str, top: int, filters: dict) -> tuple[list[dict], str]:
    if not runtime.db_path.is_file():
        return [], ""
    try:
        stamp, scoped = visible_sessions(
            core_db_path(), runtime.work_root,
            [filters["session_id"]] if filters.get("session_id") else [],
        )
    except (OSError, RuntimeError, ValueError, sqlite3.Error):
        return [], "无法确认会话来源工作区"
    if filters.get("session_id") and not scoped:
        return [], ""
    hits = retriever.search(
        runtime.db_path, query, source="session_history", top=top,
        role=filters.get("role"), filters=filters, owner_stamp=stamp, embedder=runtime.embedder,
    )
    return _visible_hits(runtime, hits), ""


async def _search_sessions(runtime: RagRuntime, args: dict) -> tuple[list[dict], str]:
    query = str(args.get("query") or "").strip()
    if not query:
        return [], "query 不能为空"
    try:
        filters = _session_filters(args.get("filters"))
    except ValueError as exc:
        return [], str(exc)
    return await asyncio.to_thread(_search_sessions_sync, runtime, query, _normal_top(args.get("top")), filters)


async def rag_search_sessions(call) -> ToolResult:
    runtime = _runtime(call)
    hits, error = await _search_sessions(runtime, call.arguments or {})
    if error:
        return _fail(call, error)
    _remember_evidence(runtime.db_path, hits)
    lines = [_fmt_session_hit(h, i + 1) for i, h in enumerate(hits)]
    meta_hits = [
        {k: h.get(k) for k in ("message_id", "role", "turn_index", "score", "snippet", "ts", "evidence_id")}
        for h in hits
    ]
    args = call.arguments if isinstance(call.arguments, dict) else {}
    return _ok(call, "\n".join(lines), {"hits": meta_hits, "query": str(args.get("query") or "")})


async def rag_sessions_search(
    request, *, work_root, data_dir
):
    """operation `rag.sessions.search`（G 组 G4）：UI 全局搜索直调，不经 agent。

    契约：``async def handler(request, *, work_root, data_dir) -> OperationResult``
    （operations_loader 注册时 partial 绑定上下文）。与工具
    rag_search_sessions 共用同一检索内核（双出口单内核）。返回结构化
    命中（message_id/session/role/snippet），UI 渲染列表 + 跳转锚点。
    """
    from lamtools_core.app import OperationResult

    payload = request.payload if hasattr(request, "payload") else (request or {})
    if not work_root:
        return OperationResult(name="rag.sessions.search", status="error", payload={"error": "缺少工作区"})
    hits, error = await _search_sessions(load_runtime(work_root, data_dir), dict(payload))
    if error:
        return OperationResult(
            name=getattr(request, "name", "rag.sessions.search"),
            status="error",
            payload={"error": error},
        )
    return OperationResult(
        name=getattr(request, "name", "rag.sessions.search"),
        payload={
            "hits": [
                {
                    "message_id": h.get("message_id"),
                    "session_id": str(h.get("doc_id") or "").removeprefix("session:"),
                    "role": h.get("role"),
                    "turn_index": h.get("turn_index"),
                    "score": round(float(h.get("score") or 0), 3),
                    "snippet": h.get("snippet", ""),
                    "ts": h.get("ts"),
                }
                for h in hits
            ],
            "query": str(payload.get("query") or ""),
            "count": len(hits),
        },
    )


async def rag_docs_search(request, *, work_root, data_dir):
    """operation `rag.docs.search`：工作区文档语义检索（搜索对话框"文档"Tab 直调）。

    与工具 rag_search 共用检索内核（retriever.search source=workspace_doc），
    返回结构化命中（doc_id/page/heading/snippet/score），UI 渲染列表。
    """
    from lamtools_core.app import OperationResult

    payload = request.payload if hasattr(request, "payload") else (request or {})
    if not isinstance(payload, dict):
        payload = {}
    query = str(payload.get("query") or "").strip()
    if not query:
        return OperationResult(
            name=getattr(request, "name", "rag.docs.search"),
            status="error",
            payload={"error": "query 不能为空"},
        )
    top = _normal_top(payload.get("top"))
    if not work_root:
        return OperationResult(name="rag.docs.search", status="error", payload={"error": "缺少工作区"})
    runtime = load_runtime(work_root, data_dir)
    hits = await asyncio.to_thread(
        retriever.search,
        runtime.db_path,
        query,
        source="workspace_doc",
        top=top,
        embedder=runtime.embedder,
    )
    hits = await asyncio.to_thread(_visible_hits, runtime, hits)
    return OperationResult(
        name=getattr(request, "name", "rag.docs.search"),
        payload={
            "hits": [
                {
                    "doc_id": h.get("doc_id"),
                    "path": str(h.get("path") or ""),
                    "title": str(h.get("title") or ""),
                    "page": h.get("page"),
                    "heading": h.get("heading", ""),
                    "score": round(float(h.get("score") or 0), 3),
                    "snippet": h.get("snippet", ""),
                }
                for h in hits
            ],
            "query": query,
            "count": len(hits),
        },
    )


async def submit_answer(call) -> ToolResult:
    args = call.arguments or {}
    answer = str(args.get("answer") or "").strip()
    citations = args.get("citations") or []
    if not answer:
        return _fail(call, "answer 不能为空")
    if not citations:
        return _fail(
            call,
            "答案必须带引用：文档引用 {doc_id, page, text} 或会话引用 {message_id, text}，"
            "且必须来自本次检索命中（不得编造页码/message_id）",
        )
    if not isinstance(citations, list) or len(citations) > 100:
        return _fail(call, "引用必须为列表，单次最多 100 条")
    runtime = _runtime(call)
    evidence = await asyncio.to_thread(_current_evidence, runtime)
    if not evidence:
        return _fail(call, "未找到本轮仍有效的检索证据，请重新检索")
    results = check_citations(answer, citations, evidence)
    bad = [r for r in results if not r["ok"]]
    if bad:
        reasons = "；".join(r["reason"] for r in bad)
        return ToolResult(
            call_id=call.id,
            name=call.name,
            status="failed",
            content=f"引用校验未通过（{len(bad)}/{len(results)}）：{reasons}",
            error="引用校验未通过",
        )
    return _ok(
        call,
        f"引用原文校验通过（{len(results)} 条，不判断结论是否成立）。请输出最终答案，并保留引用标注（[p.N] 或 [会话, msg:id]）。",
        {"verified": len(results)},
    )


_HANDLERS = {
    "rag_index": rag_index,
    "rag_search": rag_search,
    "rag_read": rag_read,
    "rag_search_sessions": rag_search_sessions,
    "submit_answer": submit_answer,
}
