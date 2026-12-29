from pathlib import Path

import pytest

from lamtools_core.attachment.files import read_text_preview


def test_preview_reads_only_the_requested_prefix(tmp_path, monkeypatch):
    path = tmp_path / "large.log"
    with path.open("wb") as output:
        output.write(b"hello")
        output.seek(5 * 1024 * 1024)
        output.write(b"x")

    def prohibit_read_all(self):
        raise AssertionError("preview must not read an entire file")

    monkeypatch.setattr(Path, "read_bytes", prohibit_read_all)
    assert read_text_preview(path, 5).startswith("hello\n\n...")


@pytest.mark.parametrize("encoding,limit", [
    ("utf-8", 7),
    ("utf-8-sig", 10),
    ("gb18030", 3),
    ("utf-16", 5),
])
def test_preview_does_not_corrupt_a_character_at_cutoff(tmp_path, encoding, limit):
    text = "\u4e2d\u6587\u6d4b\u8bd5"
    path = tmp_path / "notes.txt"
    path.write_bytes(text.encode(encoding))
    prefix, notice = read_text_preview(path, limit).split("\n\n...", 1)
    assert prefix and text.startswith(prefix)
    assert "\ufffd" not in prefix and notice


def test_exact_limit_has_no_truncation_notice(tmp_path):
    path = tmp_path / "notes.txt"
    raw = "\u4e2d\u6587".encode("utf-8")
    path.write_bytes(raw)
    assert read_text_preview(path, len(raw)) == raw.decode()
