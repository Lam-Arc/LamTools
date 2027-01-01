"""Exercise actual @file autocomplete HTTP route, including expensive file probes."""
from pathlib import Path
import os

import pytest
from fastapi.testclient import TestClient
from lamtools_core.app.http_agent_app import create_core_agent_http_app
from lamtools_core.app import file_references

@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    root = tmp_path / "workspace"
    root.mkdir()
    app = create_core_agent_http_app(core_db=tmp_path / "core.db",
        data_dir=tmp_path / "data", work_root=root)
    with TestClient(app) as client:
        created = client.post("/api/core/projects", json={"work_root": str(root), "name": "Workspace"})
        assert created.status_code in (200, 201), created.text
        yield client, root, "/api/core/projects/" + created.json()["project"]["id"]

def find(client, url, query):
    response = client.get(url + "/references", params={"q": query})
    assert response.status_code == 200, response.text
    return response.json()["items"]

def upload(client, url, name):
    response = client.post(url + "/artifacts", files={"file": (name, b"sample", "text/plain")})
    assert response.status_code == 200, response.text
    return response.json()

def test_reference_search_only_stats_matching_names(project, monkeypatch):
    client, root, url = project
    for i in range(6):
        upload(client, url, f"unrelated-library-{i}.txt")
        (root / f"unrelated-work-{i}.txt").write_text("test")
    source = root / "needle.txt"
    source.write_text("actual")
    original = Path.is_file
    probes = []
    def counted(path):
        if "unrelated-" in path.name:
            probes.append(path)
        return original(path)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "is_file", counted)
        assert find(client, url, "needle") == [{"name": source.name, "path": source.as_posix()}]
    assert probes == [], "Nonmatching files should never require special filesystem probes"

def test_reference_search_stops_at_directory_budget_even_for_empty_tree(project, monkeypatch):
    client, root, url = project
    for i in range(30):
        (root / f"directory-{i:02}").mkdir()
    original = os.walk
    visits = []
    def counted(path, *args, **kwargs):
        for row in original(path, *args, **kwargs):
            if Path(path) == root:
                visits.append(row[0])
            yield row
    with monkeypatch.context() as patch:
        patch.setattr(file_references, "MAX_REFERENCE_ENTRIES", 10)
        patch.setattr(os, "walk", counted)
        assert find(client, url, "not-present") == []
    assert len(visits) <= 10, f"visited {len(visits)} directories"

def test_reference_search_stops_after_enough_library_matches(project, monkeypatch):
    client, root, url = project
    for i in range(32):
        upload(client, url, f"result-{i:02}.txt")
    original = os.walk
    visits = []
    def counted(path, *args, **kwargs):
        if Path(path) == root:
            visits.append(path)
        yield from original(path, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(os, "walk", counted)
        items = find(client, url, "result-")
    assert len(items) == 30
    assert all(Path(item["path"]).is_file() for item in items)
    assert not visits, "Enough results already exist in the library"
