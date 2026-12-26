"""One replaceable line for tentative text in an interactive terminal."""

# user:“该它接话时反应要快”+(先显示可变草稿，只有原生提交才打印带身份的分隔行)
import shutil
from contextlib import AbstractContextManager


class DraftLine(AbstractContextManager):
    def __init__(self, stream, *, enabled=True):
        self.stream = stream
        self.enabled = enabled and stream.isatty()
        self.last = ""

    def update(self, text):
        if not self.enabled:
            return
        # Reserve two cells per code point so a CJK draft cannot wrap.
        columns = shutil.get_terminal_size().columns
        limit = min(100, (columns - 1) // 2)
        prefix = "草稿  "
        room = limit - len(prefix)
        if room < 3 or not text:
            self.clear()
            return
        suffix = "".join(c if c.isprintable() else " " for c in text[-room:])
        if len(text) > room:
            suffix = "…" + suffix[1:]
        line = prefix + suffix
        if self.last == line:
            return
        self.clear()
        self.stream.write("\r" + line)
        self.stream.flush()
        self.last = line

    def clear(self):
        if self.last:
            width = min(
                len(self.last) * 2, max(0, shutil.get_terminal_size().columns - 1)
            )
            self.stream.write("\r" + " " * width + "\r")
            self.stream.flush()
            self.last = ""

    def __exit__(self, *_):
        self.clear()
