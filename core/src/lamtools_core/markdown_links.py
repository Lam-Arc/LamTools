"""Wiki-style links shared by Library and Study."""

import re
from urllib.parse import unquote

# user:“吃掉Obsidian 和 everything 以及文件资源管理器它们的能力”+(笔记与学习共用现有双链解析规则)。
WIKILINK_RE = re.compile(r'\[\[([^\]\r\n]+)\]\]')
STANDARD_NOTE_LINK_RE = re.compile(r'(?<![!\\\[])\[([^\]\r\n]+)\]\(\s*(?:<([^<>]+)>|([^\s)]+))(?:\s+"[^"]*")?\s*\)')


def parse_wikilinks(markdown: str, *, include_markdown_notes: bool = False) -> list[dict[str, str]]:
    """Extract links outside Markdown fenced and inline code spans."""
    links: list[dict[str, str]] = []
    fence_char = ''
    fence_length = 0
    for line in markdown.splitlines():
        stripped = line.lstrip(' \t')
        indent = len(line) - len(stripped)
        fence = re.match(r'(`{3,}|~{3,})', stripped) if indent <= 3 else None
        if fence_char:
            if (
                fence and fence.group(1)[0] == fence_char
                and len(fence.group(1)) >= fence_length
                and stripped[fence.end():].strip() == ''
            ):
                fence_char = ''
                fence_length = 0
            continue
        if fence:
            fence_char = fence.group(1)[0]
            fence_length = len(fence.group(1))
            continue
        # CommonMark treats a top-level line indented by four spaces or
        # one tab as code. Keep wikilink-looking examples literal there.
        if re.match(r'^(?: {4}| {0,3}\t)', line):
            continue

        # Backtick code spans may contain any number of backticks; only a
        # closing run of the same length ends the span.
        visible: list[str] = []
        index = 0
        while index < len(line):
            if line[index] != '`':
                visible.append(line[index])
                index += 1
                continue
            end = index + 1
            while end < len(line) and line[end] == '`':
                end += 1
            marker = line[index:end]
            close = line.find(marker, end)
            if close < 0:
                visible.append(marker)
                index = end
                continue
            visible.append(' ' * (close + len(marker) - index))
            index = close + len(marker)

        text = ''.join(visible)
        for match in WIKILINK_RE.finditer(text):
            expression = match.group(1).strip()
            target, separator, label = expression.partition('|')
            target = target.strip()
            if not target:
                continue
            label = label.strip() if separator else target
            links.append({'target': target, 'label': label or target})
        if include_markdown_notes:
            # user:“检查反链能否正常跳转/返回”+(普通 Markdown 文档引用和双链都可被笔记库反查)。
            for match in STANDARD_NOTE_LINK_RE.finditer(text):
                href = match.group(2) or match.group(3)
                if href.startswith(('/', '\\')) or re.match(r'^[a-zA-Z][\w+.-]*:', href):
                    continue
                path, anchor, heading = href.partition('#')
                path = unquote(path.split('?', 1)[0])
                if path.lower().endswith(('.md', '.markdown')):
                    links.append({'target': path + anchor + unquote(heading), 'label': match.group(1)})
    return links
