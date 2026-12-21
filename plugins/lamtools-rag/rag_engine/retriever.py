"""FTS5 + vec0 混合召回 + RRF 融合 + snippet（v2 §5/§8）。

- 词法腿：FTS5 BM25（中文 trigram，≥3 字词）
- 语义腿：vec0 向量（embedder 可用时；缺失自动降级 BM25-only）
- 融合：RRF（只依赖排名，规避分数量纲不可比）
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

from .db import connect, encode_vector, l2_normalize
from .embedder import Embedder
from .session_indexer import PUBLIC_FORMAT

_logger = logging.getLogger(__name__)

_RRF_K = 60
_DEFAULT_TOP = 10
_MAX_TOP = 50


def search(
    db_path: Path,
    query: str,
    *,
    source: str = "workspace_doc",
    top: int = _DEFAULT_TOP,
    role: str | None = None,
    embedder: Embedder | None = None,
    stats: dict | None = None,
    filters: dict | None = None,
    owner_stamp: str = "",
) -> list[dict]:
    """混合检索。返回命中列表（含 snippet），按 RRF 分数降序。

    stats（可选）：传入 dict 时填充 {"fts_hits": n, "vec_hits": n}——
    评测用，让"vec 腿是否真参与"可见（防静默降级污染指标）。
    """
    top = max(1, min(int(top), _MAX_TOP))
    query = query.strip()[:512]
    if not query or not Path(db_path).is_file() or (source == "session_history" and not owner_stamp):
        return []
    where, params = _conditions(source, role, filters or {}, owner_stamp)
    embedder = embedder or Embedder(source="none")
    query_vectors = embedder.embed([query])
    conn = connect(db_path, initialize=False)
    try:
        conn.execute("BEGIN")  # FTS ranks, vec ranks and projection read the same revision.
        fts_hits = _fts(conn, query, where=where, params=params, top=top * 3)
        vec_hits = _vec(conn, query_vectors[0], where=where, params=params, top=top * 3) if query_vectors else []
    finally:
        conn.close()
    if isinstance(stats, dict):
        stats["fts_hits"] = len(fts_hits)
        stats["vec_hits"] = len(vec_hits)
    merged = _rrf([fts_hits, vec_hits], top=top)
    for hit in merged:
        hit["snippet"] = _snippet(hit.get("context", ""), query)
    return merged


_WORD_RE = re.compile(r"[\u4e00-\u9fff]{2,}|[A-Za-z0-9_-]{2,}")

# 中文疑问/虚词停用表（启发式查询切分用；P5 评估 jieba 分词对比）。
# 注意：不/没/未 不入表——否定常构成内容词（不合格/不可抗力/未履行）
_FTS_STOP = frozenset(
    "的是多少什么怎么哪些哪家哪个要吗了在去及与和为之其对向谁几如何"
    "多久几年何时哪里双方发生要求约定规定请问一下有"
)


def _fts_phrase(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _fts_query(query: str) -> str:
    """把自然语言查询转成 FTS5 OR 短语查询。

    关键：FTS5 trigram 下 MATCH 默认把整句当"短语"——查询与文档必须
    连续匹配才会命中，自然语言长句必然全 miss。因此先做启发式切分：
    去停用词 → 保留 ≥3 字的连续片段 → '"片段1" OR "片段2"'。
    限制：2 字概念词（押金/仲裁）trigram 无法匹配——这是词法腿的真实
    边界，由向量腿补齐（消融基线的一部分）。
    """
    cleaned = re.sub(r"[？?。，、：；！!（）()\s]+", " ", query)
    parts: list[str] = []
    for seg in cleaned.split(" "):
        buf = ""
        for ch in seg:
            if ch in _FTS_STOP:
                if len(buf) >= 3:
                    parts.append(buf)
                buf = ""
            else:
                buf += ch
        if len(buf) >= 3:
            parts.append(buf)
    seen: set[str] = set()
    uniq = [p for p in parts if not (p in seen or seen.add(p))]
    return " OR ".join(_fts_phrase(p) for p in (uniq[:32] or [query]))


def _fts_expanded_query(query: str) -> str:
    """窗口展开版：在基础片段上补 3-6 字滑动窗口（两阶段回退用）。

    跨停用词拼接出的超长短语在文档中往往不连续（如"提前解除劳务合同"），
    子窗口（"提前解除"/"劳务合同"/"不合格"）才是可匹配单元。
    """
    terms = _WORD_RE.findall(query)
    expanded: dict[str, None] = {}
    for width in (6, 5, 4, 3):
        for term in terms:
            for offset in range(max(0, len(term) - width + 1)):
                expanded[term[offset:offset + width]] = None
                if len(expanded) >= 64:
                    return " OR ".join(_fts_phrase(part) for part in expanded)
    return " OR ".join(_fts_phrase(part) for part in expanded)


def _conditions(source: str, role: str | None, filters: dict, owner_stamp: str) -> tuple[str, list]:
    conditions = ["c.source = ?"]
    params: list = [source]
    if source == "session_history":
        conditions.extend(["d.document_format = ?", "d.sha256 LIKE ?"])
        params.extend([PUBLIC_FORMAT, owner_stamp + ":%"])
        if filters.get("session_id"):
            conditions.append("d.path = ?")
            params.append(filters["session_id"])
        if filters.get("time_range"):
            conditions.append("c.ts BETWEEN ? AND ?")
            params.extend(filters["time_range"])
    if source == "workspace_doc":
        conditions.append("c.doc_id LIKE 'workspace:%'")
        if filters.get("page"):
            conditions.append("c.page = ?")
            params.append(filters["page"])
        if filters.get("document_format"):
            conditions.append("d.document_format = ?")
            params.append(filters["document_format"])
    if role:
        conditions.append("c.role = ?")
        params.append(role)
    return " AND ".join(conditions), params


def _fts(conn, query: str, *, where: str, params: list, top: int) -> list[dict]:
    sql = (
        "SELECT c.*, d.version AS doc_version, d.path AS path, d.title AS title, "
        "d.sha256 AS owner, d.document_format AS document_format, "
        "bm25(chunks_fts) AS rank FROM chunks_fts JOIN chunks c ON c.chunk_id=chunks_fts.chunk_id "
        "JOIN documents d ON c.doc_id=d.doc_id WHERE chunks_fts MATCH ? AND " + where +
        " ORDER BY rank, c.chunk_id LIMIT ?"
    )
    rows = conn.execute(sql, [_fts_query(query), *params, top]).fetchall()
    if not rows and (expanded := _fts_expanded_query(query)):
        rows = conn.execute(sql, [expanded, *params, top]).fetchall()
    return [{**dict(row), "score": -float(row["rank"])} for row in rows]


def _vec(conn, vector: list[float], *, where: str, params: list, top: int) -> list[dict]:
    sql = (
        "SELECT c.*, d.version AS doc_version, d.path AS path, d.title AS title, "
        "d.sha256 AS owner, d.document_format AS document_format, v.distance "
        "FROM chunks_vec v JOIN chunks c ON c.chunk_id=v.chunk_id "
        "JOIN documents d ON c.doc_id=d.doc_id "
        "WHERE v.embedding MATCH ? AND k = ? AND " + where + " ORDER BY v.distance"
    )
    rows = conn.execute(sql, [encode_vector(l2_normalize(vector)), top, *params]).fetchall()
    return [{**dict(row), "score": -float(row["distance"])} for row in rows]


def _rrf(lists_: list[list[dict]], top: int) -> list[dict]:
    """Reciprocal Rank Fusion：score = Σ 1/(K + rank)。"""
    scores: dict[int, float] = {}
    by_id: dict[int, dict] = {}
    for lst in lists_:
        for rank, hit in enumerate(lst):
            if not hit:
                continue
            by_id[hit["chunk_id"]] = hit
            scores[hit["chunk_id"]] = scores.get(hit["chunk_id"], 0.0) + 1.0 / (
                _RRF_K + rank
            )
    result = []
    for cid, score in sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:top]:
        hit = dict(by_id[cid])
        hit["score"] = score
        result.append(hit)
    return result


_WORD_RE = re.compile(r"[\u4e00-\u9fff]{2,}|[A-Za-z0-9_-]{2,}")


def _snippet(context: str, query: str, width: int = 120) -> str:
    """围绕首个命中词裁剪片段（±width/2），命中词高亮由调用方处理。"""
    terms = [t for t in _WORD_RE.findall(query) if t]
    terms.sort(key=len, reverse=True)
    pos = -1
    for t in terms:
        idx = context.find(t)
        if idx >= 0:
            pos = idx
            break
    if pos < 0:
        return context[:width] + ("…" if len(context) > width else "")
    start = max(0, pos - width // 2)
    end = min(len(context), pos + width // 2)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(context) else ""
    return prefix + context[start:end] + suffix
