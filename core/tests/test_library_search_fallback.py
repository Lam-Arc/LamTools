"""user:“这个everything依赖，你重做一下，让它更稳定一些”+(只用临时目录与隔离库检验实际 RPC)。"""

import asyncio
import subprocess
import threading

import pytest
from tests.test_library_fs_assets import store

from lamtools_core.app.operation_catalog import OperationCatalog
from lamtools_core.library import local_search
from lamtools_core.library.everything import EverythingError, EverythingProvider, SearchPage
from lamtools_core.library.operations import register_library_operations
from lamtools_core.library.service import LibraryFileService


def catalog(store, monkeypatch, fault="missing_cli"):
    provider = EverythingProvider()
    monkeypatch.setattr(provider, "resolve_es_path", lambda: None)
    if fault != "missing_cli":
        def unavailable(*args, **kwargs):
            raise EverythingError(fault, "test fault")
        monkeypatch.setattr(provider, "search", unavailable)
    rpc = OperationCatalog()
    service = LibraryFileService(store, provider)
    register_library_operations(rpc, service=service)
    return rpc, provider


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["missing_cli", "timeout", "not_running", "launch_failed", "incompatible"])
async def test_real_files_without_install_or_index(tmp_path, monkeypatch, store, fault):
    root = tmp_path / "folder"
    root.mkdir()
    (root / "A").mkdir()
    (root / "A" / "报告.PDF").write_bytes(b"123")
    (root / "不要报告.png").touch()
    (tmp_path / "报告.pdf").write_bytes(b"1234")
    rpc, _ = catalog(store, monkeypatch, fault)
    result = await rpc.execute("libraryfs.search", {
        "scope": str(root), "query": "报告", "kinds": ["document"], "size_min": 2,
    })
    data = result.payload
    assert result.status == "ok" and "error" not in data
    assert data["source"] == "local" and data["index_error"] == fault
    assert data["total_exact"] and data["total"] == 1
    assert data["items"][0]["name"] == "报告.PDF"


@pytest.mark.asyncio
async def test_partial_snapshot_does_not_switch_index_or_mix_queries(tmp_path, monkeypatch, store):
    root = tmp_path / "folder"
    root.mkdir()
    for i in range(12):
        (root / f"{i}.txt").touch()
    monkeypatch.setattr(local_search, "MAX_ENTRIES", 5)
    rpc, provider = catalog(store, monkeypatch)
    args = {"query": "*.txt", "scope": str(root), "limit": 3, "resumable": True}
    first = (await rpc.execute("libraryfs.search", args)).payload
    assert first["has_more"] and first["total"] is None and not first["total_exact"]
    assert "部分" in first["search_notice"]
    monkeypatch.setattr(provider, "search", lambda _: pytest.fail("do not mix pages"))
    args.update(offset=3, cursor=first["cursor"])
    second = (await rpc.execute("libraryfs.search", args)).payload
    assert not second["has_more"]
    assert len({i["path"] for i in first["items"] + second["items"]}) == 5
    changed = (await rpc.execute("libraryfs.search", {**args, "query": "*.md"})).payload
    assert changed["error"]["code"] == "invalid_search_cursor"


@pytest.mark.asyncio
async def test_global_search_is_never_claimed_as_full_disk(tmp_path, monkeypatch, store):
    root = tmp_path / "only"
    root.mkdir()
    (root / "topic.txt").touch()
    monkeypatch.setattr(local_search, "default_roots", lambda recent: [str(root)])
    rpc, _ = catalog(store, monkeypatch)
    for args in [{}, {"query": "topic"}]:
        page = (await rpc.execute("libraryfs.search", args)).payload
        assert page["total"] is None and page["total_exact"] is False and len(page["items"]) == 1
        assert "部分" in page["search_notice"] or "常用" in page["search_notice"]


@pytest.mark.asyncio
async def test_cancel_stops_scan_and_does_not_replay_stale_entries(tmp_path, monkeypatch, store):
    rpc, _ = catalog(store, monkeypatch, "timeout")
    started = threading.Event()
    ended = threading.Event()

    def waiting(spec, cancel, **kwargs):
        started.set()
        if cancel.wait(2):
            ended.set()
        raise EverythingError("cancelled", "cancelled")

    monkeypatch.setattr(local_search, "scan", waiting)
    task = asyncio.create_task(rpc.execute("libraryfs.search", {"scope": str(tmp_path), "search_id": "one"}))
    assert await asyncio.to_thread(started.wait, 1)
    assert (await rpc.execute("libraryfs.search.cancel", {"search_id": "one"})).payload["cancelled"]
    assert (await task).payload["error"]["code"] == "cancelled"
    assert ended.is_set()


@pytest.mark.asyncio
async def test_filters_and_failure_are_not_silently_dropped(tmp_path, monkeypatch, store):
    rpc, _ = catalog(store, monkeypatch)
    root = tmp_path / "assets"
    root.mkdir()
    path = root / "A picture.png"
    path.write_bytes(b"abc")
    await store.update_path(str(path), favorite=True, tags=["art"])
    (root / "B picture.png").write_bytes(b"1234")
    page = (await rpc.execute("libraryfs.search", {
        "query": "picture size:>2 ext:png", "scope": str(root), "tags": ["art"], "favorite_only": True,
    })).payload
    assert [row["name"] for row in page["items"]] == [path.name]
    assert page["items"][0]["asset"]["favorite"]
    for arg in [{"query": "regex:foo", "scope": str(root)}, {"scope": str(root / "missing")}]:
        data = (await rpc.execute("libraryfs.search", arg)).payload
        assert data["error"]["message"] and data["total"] is None and data["source"] == "local"


@pytest.mark.asyncio
async def test_index_success_and_query_errors_never_fall_back(tmp_path, monkeypatch, store):
    rpc, provider = catalog(store, monkeypatch)
    monkeypatch.setattr(local_search, "scan", lambda *args, **kw: pytest.fail("unexpected scan"))
    monkeypatch.setattr(provider, "search", lambda spec: SearchPage([], 0, 0, 60, 1, spec.query))
    args = {"scope": str(tmp_path), "query": "needle"}
    data = (await rpc.execute("libraryfs.search", args)).payload
    assert data["source"] == "everything" and data["total"] == 0

    def invalid(spec):
        raise EverythingError("invalid_query", "bad query")

    monkeypatch.setattr(provider, "search", invalid)
    assert (await rpc.execute("libraryfs.search", args)).payload["error"]["code"] == "invalid_query"


@pytest.mark.asyncio
async def test_timeout_during_probe_is_not_a_backend_disconnect(tmp_path, monkeypatch, store):
    rpc, provider = catalog(store, monkeypatch)
    monkeypatch.setattr(provider, "resolve_es_path", lambda: str(tmp_path / "es.exe"))
    monkeypatch.setattr(provider, "_everything_install_path", lambda: "")
    monkeypatch.setattr(provider, "_bundled_setup", lambda: None)
    def timeout(*args, **kw):
        raise subprocess.TimeoutExpired("test", 1)
    monkeypatch.setattr(subprocess, "run", timeout)
    result = await rpc.execute("libraryfs.status")
    assert result.status == "ok" and result.payload["search_available"]
    assert result.payload["state"] == "timeout"


def test_discovery_recovers_after_file_appears_or_moves(tmp_path, monkeypatch):
    provider = EverythingProvider()
    first = tmp_path / "first.exe"
    second = tmp_path / "second.exe"
    monkeypatch.setattr(provider, "_candidates", lambda: [first, second])
    assert provider.resolve_es_path() is None
    first.touch()
    assert provider.resolve_es_path() == str(first)
    first.rename(second)
    assert provider.resolve_es_path() == str(second)


@pytest.mark.asyncio
async def test_newly_indexed_file_cannot_be_displayed_as_zero_results(tmp_path, monkeypatch, store):
    rpc, provider = catalog(store, monkeypatch)
    path = tmp_path / "new.txt"
    path.touch()
    def export(args, **kwargs):
        if "-export-csv" in args:
            with open(args[args.index("-export-csv")+1], "w", encoding="utf8") as handle:
                handle.write(f'"new.txt","{tmp_path}",0,,,txt,A\n')
        return subprocess.CompletedProcess(args, 0, b"0", b"")
    monkeypatch.setattr(provider, "_run", export)
    page = (await rpc.execute("libraryfs.search", {"scope": str(tmp_path), "query": "new.txt"})).payload
    assert page["items"][0]["name"] == path.name
    assert page["total"] == 1
    assert page["source"] == "everything"


@pytest.mark.asyncio
async def test_broken_index_export_falls_back(tmp_path, monkeypatch, store):
    rpc, provider = catalog(store, monkeypatch)
    path = tmp_path / "new.txt"
    path.touch()
    def export(args, **kwargs):
        if "-export-csv" in args:
            with open(args[args.index("-export-csv")+1], "wb") as handle:
                handle.write(b'broken,data')
        return subprocess.CompletedProcess(args, 0, b"1", b"")
    monkeypatch.setattr(provider, "_run", export)
    page = (await rpc.execute("libraryfs.search", {"scope": str(tmp_path), "query": "new.txt"})).payload
    assert page["source"] == "local" and page["items"][0]["name"] == path.name


@pytest.mark.asyncio
async def test_export_folder_unwritable_falls_back(tmp_path, monkeypatch, store):
    rpc, provider = catalog(store, monkeypatch)
    path = tmp_path / "note.txt"
    path.touch()

    def denied(*args, **kwargs):
        raise PermissionError("No space for ES temporary file")

    monkeypatch.setattr(provider, "search", denied)
    page = (await rpc.execute("libraryfs.search", {"scope": str(tmp_path), "query": "note.txt"})).payload
    assert page["source"] == "local" and page["items"][0]["name"] == path.name
