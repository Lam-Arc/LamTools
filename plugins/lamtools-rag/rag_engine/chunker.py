"""heading-aware 分片（v2 §6）：文档 → 页 → 块。

规则：
- 块不跨标题（标题链锚点，合同"第X条"整条一块）；
- 默认 token 预算 400（评测集校准，P5）；
- 超预算段落按句子边界补切；
- 合同/结构化文档场景关闭 overlap（锚点天然分界）。
"""
from __future__ import annotations

import re

DEFAULT_BUDGET_TOKENS = 400
_SENTENCE_END_RE = re.compile(r"[。！？!?；;]")

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_PAGE_RE = re.compile(r"^##\s+[Pp]age\s+(\d+)\s*$")


def estimate_tokens(text: str) -> int:
    """中文为主文本的近似：约 2 字符 / token。"""
    return max(1, len(text) // 2)


def _text_spans(text: str, start: int, end: int, budget: int):
    """Keep original character positions; hard-cut a sentence with no safe break."""
    width = max(1, budget) * 2
    while start < end:
        stop = min(end, start + width)
        if stop < end:
            sentence_break = max(
                (m.end() for m in _SENTENCE_END_RE.finditer(text, start, stop)),
                default=start,
            )
            if sentence_break > start:
                stop = sentence_break
            else:
                whitespace = max(text.rfind(" ", start, stop), text.rfind("\n", start, stop))
                if whitespace > start:
                    stop = whitespace + 1
        left, right = start, stop
        while left < right and text[left].isspace():
            left += 1
        while right > left and text[right - 1].isspace():
            right -= 1
        if right > left:
            yield left, right
        start = stop


def split_document(
    markdown: str,
    *,
    budget: int = DEFAULT_BUDGET_TOKENS,
) -> list[dict]:
    """Split the normalized markdown without changing its original coordinates."""
    blocks: list[dict] = []
    heading_chain: list[tuple[int, str]] = []
    page = 1
    offset = 0
    pending_start: int | None = None

    def flush(end: int) -> None:
        nonlocal pending_start
        if pending_start is None:
            return
        heading = " / ".join(title for _level, title in heading_chain)
        for start, stop in _text_spans(markdown, pending_start, end, budget):
            text = markdown[start:stop]
            blocks.append({
                "page": page,
                "heading": heading,
                "block_type": "heading" if text.startswith("#") else "paragraph",
                "context": text,
                "char_offset": start,
                "char_end_offset": stop,
                "tokens": estimate_tokens(text),
            })
        pending_start = None

    for line in markdown.splitlines(keepends=True):
        page_m = _PAGE_RE.match(line)
        head_m = _HEADING_RE.match(line)
        if page_m:
            flush(offset)
            page = int(page_m.group(1))
            heading_chain = []
        elif head_m:
            flush(offset)
            level = len(head_m.group(1))
            heading_chain = [h for h in heading_chain if h[0] < level]
            heading_chain.append((level, head_m.group(2).strip()))
            pending_start = offset
        elif not line.strip():
            flush(offset)
        elif pending_start is None:
            pending_start = offset
        offset += len(line)
    flush(offset)
    return blocks
