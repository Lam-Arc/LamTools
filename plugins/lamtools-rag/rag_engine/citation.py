"""引用校验规则层（v2 §11；P4 与 submit_answer 接线，P1 先行实现）。

规则（确定性，零成本）：
1. 文档引用：doc_id + page 必须存在于本次检索命中集；原文片段与命中文本归一化后一致；
2. 会话引用：message_id 必须存在于命中集；片段同校验。
P4 将叠加可选 LLM 层（断言与引用支持关系核对）。
"""
from __future__ import annotations

import re


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def check_citations(
    answer: str, citations: list[dict], hits: list[dict]
) -> list[dict]:
    """Validate reference identity and quotation, not the truth of the answer."""
    del answer
    results: list[dict] = []
    for citation in citations or []:
        if not isinstance(citation, dict):
            results.append({"ok": False, "reason": "引用字段无效"})
            continue
        doc_id = citation.get("doc_id")
        page = citation.get("page")
        message_id = citation.get("message_id")
        raw = citation.get("text")
        evidence_id = citation.get("evidence_id")
        quote = _norm(raw) if isinstance(raw, str) and len(raw) <= 12000 else ""
        if not quote or bool(doc_id) == bool(message_id):
            results.append({"ok": False, "reason": "需指定唯一引用目标和非空原文片段"})
            continue
        candidates = [
            hit for hit in hits if not evidence_id or evidence_id == hit.get("evidence_id")
        ]
        if doc_id:
            candidates = [
                hit for hit in candidates
                if hit.get("source") in ("workspace_doc", "artifact")
                and hit.get("doc_id") == doc_id
                and type(page) is int and hit.get("page") == page
            ]
        else:
            candidates = [
                hit for hit in candidates
                if hit.get("source") == "session_history"
                and hit.get("message_id") == message_id
            ]
        ok = any(quote in _norm(hit.get("context", "")) for hit in candidates)
        results.append({
            "ok": ok,
            "reason": "" if ok else "本轮命中没有该引用目标及该位置上的精确原文",
        })
    return results
