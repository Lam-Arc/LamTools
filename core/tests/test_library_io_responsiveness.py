import threading
import time

import pytest

from lamtools_core.library import service as library
from lamtools_core.library.service import LibraryFileService


class EmptyStore:
    async def touch_path(self, path, *, create):
        return None

    async def assets_for_paths(self, paths):
        return {}


@pytest.mark.asyncio
async def test_library_paths_do_not_probe_the_filesystem_on_the_event_loop(tmp_path, monkeypatch):
    svc = LibraryFileService(EmptyStore(), None)
    path = tmp_path / "note.txt"
    path.write_text("hello", encoding="utf-8")
    loop_thread = threading.get_ident()
    calls = []
    roots = [{"path": str(tmp_path), "name": "test", "kind": "place"}]

    def slow_roots():
        calls.append(("roots", threading.get_ident()))
        time.sleep(0.035)
        return roots

    normalize = library.normalize_path
    fallback = library._fallback_hit

    def record_normalize(value):
        calls.append(("normalize", threading.get_ident()))
        time.sleep(0.035)
        return normalize(value)

    def record_fallback(value):
        calls.append(("fallback", threading.get_ident()))
        time.sleep(0.035)
        return fallback(value)

    monkeypatch.setattr(svc, "_list_roots", slow_roots)
    monkeypatch.setattr(library, "normalize_path", record_normalize)
    monkeypatch.setattr(library, "_fallback_hit", record_fallback)

    assert (await svc.browse(""))["roots"] == roots
    assert (await svc.browse(str(tmp_path)))["entries"][0]["name"] == "note.txt"
    assert (await svc.stat(str(path)))["item"]["size"] == 5
    assert (await svc.preview(str(path)))["text"] == "hello"
    assert await svc.raw_path(str(path)) == path
    assert (await svc.stat(str(tmp_path / "missing")))["error"]
    assert (await svc.preview(str(tmp_path / "missing")))["kind"] == "missing"
    with pytest.raises(FileNotFoundError):
        await svc.raw_path(str(tmp_path / "missing"))

    assert {name for name, _ in calls} == {"roots", "normalize", "fallback"}
    assert all(thread != loop_thread for _, thread in calls), calls
