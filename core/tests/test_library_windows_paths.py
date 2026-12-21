import ctypes
import os
from pathlib import Path

import pytest

from lamtools_core.library.everything import EverythingProvider, SearchSpec
from lamtools_core.library.identity import normalize_path, path_key
from lamtools_core.library.service import LibraryFileService

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows 路径")


class EmptyAssets:
    async def assets_for_paths(self, paths):
        return {}


@pytest.mark.asyncio
async def test_library_disk_click_and_bare_letter_resolve_to_root(tmp_path, monkeypatch):
    # user:“修，如有类似问题都修”+(从盘符按钮或地址输入进入同一个磁盘根目录)。
    drive = tmp_path.drive
    monkeypatch.chdir(tmp_path)
    service = LibraryFileService(EmptyAssets(), None)
    visited = []

    def scan(path, *_):
        visited.append(Path(path))
        return []

    monkeypatch.setattr(service, "_scan_dir", scan)
    root = next(item["path"] for item in (await service.roots())["roots"] if item["name"] == drive)
    for path in (root, drive, drive + "/"):
        page = await service.browse(path)
        assert Path(page["path"]) == Path(tmp_path.anchor)
        assert page["parent"] == ""
    assert visited == [Path(tmp_path.anchor)] * 3


def test_windows_search_scope_uses_the_disk_root_and_rejects_drive_relative_paths(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    drive = tmp_path.drive
    # The native ES command line must receive an absolute drive, including the separator.
    provider = EverythingProvider()
    assert provider._filter_args(SearchSpec(scope=drive)) == ["-path", tmp_path.anchor]
    with pytest.raises(ValueError):
        normalize_path(drive + "temp")
    with pytest.raises(ValueError):
        normalize_path(r"\Windows")


def test_unc_share_root_has_one_path_key(monkeypatch):
    monkeypatch.setattr(ctypes.windll.kernel32, "GetLongPathNameW", lambda *_: 0)
    root = r"\\server\share"
    assert normalize_path(root) == normalize_path(root + "\\")
    assert path_key(root) == path_key(root + "\\")
    assert Path(normalize_path(root)).parent == Path(normalize_path(root))


def test_directory_picker_uses_the_same_drive_root_as_library(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from lamtools_core.app.http_agent_app import create_core_agent_http_app
    from tests.test_core_http_agent_app import _initialize_websocket, _receive_rpc_response

    monkeypatch.chdir(tmp_path)
    app = create_core_agent_http_app(core_db=tmp_path / "core.db", data_dir=tmp_path / "data", work_root=tmp_path)
    with TestClient(app) as client, client.websocket_connect("/api/core/app-server") as websocket:
        root = client.get("/api/core/browse-directory", params={"path": tmp_path.drive})
        assert root.status_code == 200
        assert root.json()["path"] == tmp_path.anchor
        assert client.get("/api/core/browse-directory", params={"path": tmp_path.drive + "folder"}).status_code == 400
        _initialize_websocket(websocket)
        for i, path in enumerate((tmp_path.drive, tmp_path.anchor), 3):
            websocket.send_json({"id": i, "method": "libraryfs.browse", "params": {"path": path}})
            result = _receive_rpc_response(websocket, i)["result"]
            assert result["path"] == tmp_path.anchor
            assert all(Path(entry["path"]).parent == Path(tmp_path.anchor) for entry in result["entries"])
            assert result["entries"]
