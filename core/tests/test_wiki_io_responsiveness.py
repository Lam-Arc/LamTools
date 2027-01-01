from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading

import pytest
from fastapi.testclient import TestClient

from lamtools_core.app import wiki_library
from lamtools_core.app.http_agent_app import create_core_agent_http_app


@pytest.mark.parametrize("operation", ["library.wiki.list", "library.wiki.read"])
def test_wiki_io_does_not_block_other_requests(tmp_path, isolated_config_root, monkeypatch, operation):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    target = wiki / "guide.md"
    target.write_text("# Guide\n\nContents\n", encoding="utf-8")
    (wiki / "README.md").write_text("# Index\n\n## Start\n\n[Guide](guide.md)\n", encoding="utf-8")
    monkeypatch.setattr(wiki_library, "wiki_root", lambda: wiki)
    app = create_core_agent_http_app(core_db=tmp_path / "core.db", data_dir=tmp_path / "data", work_root=workspace)
    entered, release = threading.Event(), threading.Event()
    real_read = Path.read_text

    def slow_read(path, *args, **kwargs):
        if path == target and not entered.is_set():
            entered.set()
            assert release.wait(5)
        return real_read(path, *args, **kwargs)

    with TestClient(app) as client, client.websocket_connect("/api/core/app-server") as ws:
        ws.send_json({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "wiki-ui"}}})
        while ws.receive_json().get("id") != 1:
            pass
        response = client.post("/api/core/projects", json={"name": "Independent", "work_root": str(workspace)})
        assert response.status_code in (200, 201), response.text
        url = "/api/core/projects/" + response.json()["project"]["id"]
        monkeypatch.setattr(Path, "read_text", slow_read)
        ws.send_json({"id": 2, "method": operation, "params": {"slug": "guide"}})
        try:
            assert entered.wait(5), "real wiki read not reached"
            with ThreadPoolExecutor(max_workers=1) as pool:
                pending = pool.submit(client.get, url)
                try:
                    assert pending.result(timeout=2).status_code == 200
                finally:
                    release.set()
            while True:
                reply = ws.receive_json()
                if reply.get("id") == 2:
                    break
            result = reply["result"]
            if operation.endswith(".read"):
                assert result["content"] == "# Guide\n\nContents\n"
            else:
                assert result["navigation"]["groups"][0]["articles"] == ["guide"]
                assert {a["slug"] for a in result["articles"]} == {"README", "guide"}
        finally:
            release.set()


def test_scan_survives_disappearing_article(tmp_path, monkeypatch):
    target = tmp_path / "gone.md"
    target.write_text("# Gone", encoding="utf-8")
    (tmp_path / "present.md").write_text("# Present", encoding="utf-8")
    monkeypatch.setattr(wiki_library, "wiki_root", lambda: tmp_path)
    real_read = Path.read_text

    def disappearing(path, *args, **kwargs):
        text = real_read(path, *args, **kwargs)
        if path == target:
            path.unlink()
        return text

    monkeypatch.setattr(Path, "read_text", disappearing)
    assert [a["slug"] for a in wiki_library.scan_wiki()] == ["present"]
