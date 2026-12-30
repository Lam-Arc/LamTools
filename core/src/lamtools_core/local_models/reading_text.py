"""Read-aloud planning. A clause is the smallest playable and seekable unit."""
# user:“做一个最好的 TTS，最有情感，最快，性能最好”+(首句尽早出声，后续保留完整语义，语调和停顿随上下文走)。
from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata

STYLES = ("natural", "soft", "bright", "serious", "curious")
HAN = r"\u3400-\u9fff"
_LETTERS = re.compile(rf"[A-Za-z0-9{HAN}]")
_TOKEN = re.compile(r"[A-Za-z]+(?:['’-][A-Za-z]+)*|\d+(?:[.:]\d+)*|[。！？!?…]+|.")
_TRAILING = "，。？！…、；：,.?!:;】）》」』”’\"'"
_SOFT = re.compile(r"别急|别着急|放心|没关系|慢慢|辛苦|晚安|我在呢|抱歉|遗憾|难过|抱抱|休息|睡吧|轻轻|悄悄|sorry|take your time|good night", re.I)
_SERIOUS = re.compile(r"注意|危险|请勿|务必|失败|错误|警告|小心|禁止|不要|停止|warning|error|danger|failed", re.I)
_BRIGHT = re.compile(r"太好了|真棒|恭喜|成功|喜欢|好消息|好耶|太棒|开心|惊喜|漂亮|终于|太酷|[🎉✨🥳]|great news|amazing|congratulations", re.I)
_DIGITS = str.maketrans("0123456789", "零一二三四五六七八九")


@dataclass(frozen=True, slots=True)
class Clause:
    text: str
    style: str
    pause_ms: int


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x09\x0b-\x1f\x7f\u200b-\u200f\u202a-\u202e\ufeff]", " ", text)
    if re.search(rf"[{HAN}]", text):
        text = re.sub(r"(?<![0-9.])([-+]?\d{1,12}(?:\.\d{1,12})?)\s*[%％]", r"百分之\1", text)
        text = re.sub(r"(?<=\d)℃", "摄氏度", text)
        text = re.sub(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?![:\d])",
                      lambda m: f"{int(m[1])}点" + (f"{int(m[2])}分" if int(m[2]) else "整"), text)
    # The number FST is for ordinary numerals, not account-like strings.
    text = re.sub(r"\d{12,}", lambda m: m[0].translate(_DIGITS), text)
    return re.sub(r"[ \u3000]+", " ", text).strip()


def expression(text: str) -> str:
    if _SERIOUS.search(text):
        return "serious"
    if _SOFT.search(text):
        return "soft"
    if re.search(r"[？?]", text):
        return "curious"
    if _BRIGHT.search(text) or re.search(r"[！!]", text):
        return "bright"
    if "…" in text:
        return "soft"
    return "natural"


def _chunks(line: str, first: bool):
    # One Chinese character weighs one syllable. Latin words and numbers are
    # kept together whenever possible; bound both token width and model context.
    block = ""
    weight = 0
    pause_at = 0
    for item in _TOKEN.finditer(line):
        word = item[0]
        if len(word) > 32:
            if block.strip():
                yield block.strip()
                first = False
            for pos in range(0, len(word), 24):
                yield word[pos:pos + 24]
            first, block, weight, pause_at = False, "", 0, 0
            continue
        size = (len(word) + 1) // 2 if word.isascii() else 1
        if word.isspace() or word[0] in _TRAILING:
            size = 0
        limit = 14 if first else 32
        if block and (weight + size > limit or len(block) + len(word) > 90):
            cut = pause_at if pause_at > len(block) // 3 else len(block)
            if block[:cut].strip():
                yield block[:cut].strip()
                first = False
            block = block[cut:].lstrip()
            weight, pause_at = len(block), 0
        block += word
        weight += size
        if word[-1] in "，、；：,;: ":
            pause_at = len(block)
        if (word[-1] in "，,；;" and weight >= (5 if first else 18)
                or word[-1] in "。！？!?…" or word == "." and (item.end() == len(line) or line[item.end()].isspace())):
            yield block.strip()
            first, block, weight, pause_at = False, "", 0, 0
    if block.strip():
        yield block.strip()


def plan(text: str, style: str = "auto") -> list[Clause]:
    if style != "auto" and style not in STYLES:
        raise ValueError("invalid")
    parts = []
    for paragraph in normalize(text).split("\n"):
        base = len(parts)
        for chunk in _chunks(paragraph.strip(), not parts):
            if not _LETTERS.search(chunk):
                continue
            mood = expression(chunk) if style == "auto" else style
            punctuation = chunk[-1]
            pause = (410 if punctuation == "…" else 230 if punctuation in ".。！？!?"
                     else 145 if punctuation in ":：；;" else 95 if punctuation in "，,、" else 32)
            parts.append(Clause(chunk, mood, int(pause * {"soft": 1.18, "bright": .85}.get(mood, 1))))
            if len(parts) > 2048:
                raise ValueError("long")
        if len(parts) > base:
            last = parts[-1]
            parts[-1] = Clause(last.text, last.style, max(last.pause_ms, 340))
    if not parts:
        raise ValueError("empty")
    last = parts[-1]
    parts[-1] = Clause(last.text, last.style, 70)
    return parts


def passages(text: str, style: str = "auto", *, paragraph_pause_ms: int | None = None) -> list[Clause]:
    """Give the expressive model the full conversation beat, not one prompt per comma."""
    if style not in ("auto", *STYLES):
        raise ValueError("invalid")
    segments: list[Clause] = []
    blank = False
    for line in normalize(text).split("\n"):
        if not _LETTERS.search(line):
            blank = True
            continue
        # The codec typically leaves only ~0.1 s between lines. Give a real
        # paragraph a breath; compact lists should still sound like a list.
        if segments:
            prev = segments[-1]
            pause = (round(paragraph_pause_ms * 1.4) if blank else paragraph_pause_ms) if paragraph_pause_ms is not None else (440 if blank or len(prev.text) >= 32 else 230)
            segments[-1] = Clause(prev.text, prev.style, pause)
        blank = False
        start = 0
        while start < len(line):
            # Keep Chinese phrases, English words and numbers intact where possible.
            end = start
            stop = loose = weight = 0
            for ch in line[start:start + 240]:
                weight += 3 if ord(ch) > 255 else 1
                if weight > 180:
                    break
                end += 1
                if ch in "。？！?!…" or ch == "." and line[end:end + 1].isspace():
                    stop = end
                elif ch in "，；：、,;: ":
                    loose = end
            if end < len(line):
                if stop:
                    end = stop
                elif loose:
                    end = loose
            phrase = line[start:end].strip()
            if _LETTERS.search(phrase):
                pause = 0 if end == len(line) else (180 if stop else 55)
                segments.append(Clause(phrase, style, pause))
            start = end
            if len(segments) > 2048:
                raise ValueError("long")
    if not segments:
        raise ValueError("empty")
    return segments
