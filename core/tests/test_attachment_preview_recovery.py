from __future__ import annotations

import io
import os
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from lamtools_core.app.http_agent_app import create_core_agent_http_app
from lamtools_core.attachment import service as attachment


@pytest.fixture
def client(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.setattr("lamtools_core.app.http_agent_app.bundled_plugins_dir", lambda: tmp_path / "plugins")
    app = create_core_agent_http_app(core_db=tmp_path / "core.db", work_root=root, data_dir=tmp_path / "data")
    with TestClient(app, raise_server_exceptions=False) as api:
        yield api


def upload(client, name, content, mime):
    response = client.post("/api/core/sessions/s/attachments", files={"file": (name, content, mime)})
    assert response.status_code == 200, response.text
    return response.json()


def test_large_image_preview_has_normal_error_response_and_original_download(client, monkeypatch):
    image = io.BytesIO()
    Image.new("RGB", (20, 20)).save(image, "PNG")
    raw = image.getvalue()
    item = upload(client, "large.png", raw, "image/png")
    # Exercise Pillow's real pixel-limit exception without allocating a huge image.
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100)
    response = client.get(f"/api/core/attachments/{item['id']}/preview")
    assert response.status_code == 200, response.text
    assert response.json()["error_code"] == "image_decode_failed"
    assert client.get(f"/api/core/attachments/{item['id']}/download").content == raw


@pytest.mark.parametrize("failure,expected", [(PermissionError, "file_unreadable"), (FileNotFoundError, "file_missing")])
def test_text_preview_handles_file_becoming_unavailable(client, monkeypatch, failure, expected):
    item = upload(client, "notes.txt", b"read me", "text/plain")
    def fail(path):
        raise failure("simulated unavailable after stat")
    monkeypatch.setattr(attachment, "read_text_preview", fail)
    response = client.get(f"/api/core/attachments/{item['id']}/preview")
    assert response.status_code == 200, response.text
    meta = response.json()
    assert meta["error_code"] == expected
    assert meta["text"] is None


@pytest.mark.parametrize("kind", ["text", "image"])
def test_preview_disk_io_runs_outside_http_event_loop(client, monkeypatch, kind):
    if kind == "text":
        item = upload(client, "notes.txt", b"hello", "text/plain")
        owner, name = attachment, "read_text_preview"
    else:
        image = io.BytesIO()
        Image.new("RGB", (8, 8)).save(image, "PNG")
        item = upload(client, "image.png", image.getvalue(), "image/png")
        owner, name = Image, "open"
    real = getattr(owner, name)
    threads = []
    def spy(*args, **kwargs):
        threads.append(threading.get_ident())
        return real(*args, **kwargs)
    monkeypatch.setattr(owner, name, spy)
    event_loop = []
    real_preview = attachment.AttachmentService.preview
    async def capture(self, *args, **kwargs):
        event_loop.append(threading.get_ident())
        return await real_preview(self, *args, **kwargs)
    monkeypatch.setattr(attachment.AttachmentService, "preview", capture)
    response = client.get(f"/api/core/attachments/{item['id']}/preview")
    assert response.status_code == 200, response.text
    assert response.json()["error_code"] == ""
    assert event_loop and threads and all(thread != event_loop[0] for thread in threads)

def test_download_missing_id_reports_not_found(client):
    result = client.get("/api/core/attachments/no-such-attachment/download")
    assert result.status_code == 404, result.text
    assert result.json()["detail"] == "Attachment not found"


def test_invalid_attachment_session_reports_not_found(client):
    result = client.get("/api/core/sessions/invalid%20session/attachments")
    assert result.status_code == 404, result.text


def test_attachment_list_does_not_resolve_registered_path_again(client, monkeypatch):
    item = upload(client, "notes.txt", b"hello", "text/plain")
    original = Path.resolve
    called = []
    event_loop = []
    original_list = attachment.AttachmentService.list

    def spy(self, *args, **kwargs):
        if self.name == "notes.txt" and self.parent.name == Path(item["path"]).parent.name:
            called.append(threading.get_ident())
        return original(self, *args, **kwargs)

    async def capture(self, *args, **kwargs):
        event_loop.append(threading.get_ident())
        return await original_list(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", spy)
    monkeypatch.setattr(attachment.AttachmentService, "list", capture)
    response = client.get("/api/core/sessions/s/attachments")
    assert response.status_code == 200, response.text
    assert response.json()["attachments"][0]["path"] == item["path"]
    assert event_loop and not called


def test_attachment_download_disk_probe_is_off_loop(client, monkeypatch):
    item = upload(client, "notes.txt", b"hello", "text/plain")
    original = os.stat
    called = []
    event_loop = []
    original_get = attachment.AttachmentService.get

    def spy(self, *args, **kwargs):
        if not isinstance(self, int) and Path(os.fsdecode(self)).name == "notes.txt":
            called.append(threading.get_ident())
        return original(self, *args, **kwargs)

    async def capture(self, *args, **kwargs):
        event_loop.append(threading.get_ident())
        return await original_get(self, *args, **kwargs)

    original_is_file = Path.is_file

    def spy_is_file(self, *args, **kwargs):
        if self.name == "notes.txt":
            called.append(threading.get_ident())
        return original_is_file(self, *args, **kwargs)

    monkeypatch.setattr(Path, "is_file", spy_is_file)
    monkeypatch.setattr(os, "stat", spy)
    monkeypatch.setattr(attachment.AttachmentService, "get", capture)
    response = client.get(f"/api/core/attachments/{item['id']}/download")
    assert response.status_code == 200 and response.content == b"hello"
    assert event_loop and called and all(t != event_loop[0] for t in called)


def test_attachment_download_unreadable_file_reports_cause(client, monkeypatch):
    item = upload(client, "notes.txt", b"hello", "text/plain")
    original = os.stat

    def inaccessible(self, *args, **kwargs):
        if not isinstance(self, int) and Path(os.fsdecode(self)).name == "notes.txt":
            raise PermissionError("simulated access denied")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(os, "stat", inaccessible)
    response = client.get(f"/api/core/attachments/{item['id']}/download")
    assert response.status_code == 403, response.text
    assert response.json()["detail"] == "Attachment file unreadable"

@pytest.mark.parametrize("replacement", ["missing", "directory"])
def test_download_deleted_or_replaced_file_is_not_found(client, replacement):
    item = upload(client, "notes.txt", b"hello", "text/plain")
    path = Path(item["path"])
    path.unlink()
    if replacement == "directory":
        path.mkdir()
    result = client.get(f"/api/core/attachments/{item['id']}/download")
    assert result.status_code == 404, result.text
    assert result.json()["detail"] == "Attachment file missing"


def test_attachment_download_retains_range_and_filename(client):
    item = upload(client, "notes.txt", b"abcdef", "text/plain")
    result = client.get(f"/api/core/attachments/{item['id']}/download", headers={"Range": "bytes=1-3"})
    assert result.status_code == 206 and result.content == b"bcd"
    assert result.headers["content-range"] == "bytes 1-3/6"
    assert "notes.txt" in result.headers["content-disposition"]


def test_attachment_download_storage_failure_is_retryable(client, monkeypatch):
    item = upload(client, "notes.txt", b"hello", "text/plain")
    original = os.stat

    def unavailable(path, *args, **kwargs):
        if not isinstance(path, int) and Path(os.fsdecode(path)).name == "notes.txt":
            raise OSError("simulated unavailable storage")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", unavailable)
    response = client.get(f"/api/core/attachments/{item['id']}/download")
    assert response.status_code == 503, response.text
    assert response.json()["detail"] == "Attachment storage unavailable"

def _replace_with_symlink(path, target):
    path.unlink()
    try:
        path.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation not available")

@pytest.mark.parametrize("replacement", ["loop", "directory", "different_extension", "same_extension"])
def test_attachment_stale_path_metadata_and_open(client, monkeypatch, tmp_path, replacement):
    item = upload(client, "notes.txt", b"hello", "text/plain")
    path = Path(item["path"])
    opened = []
    monkeypatch.setattr(attachment, "open_with_default_app", opened.append)
    if replacement == "directory":
        path.unlink()
        path.mkdir()
    elif replacement == "loop":
        _replace_with_symlink(path, path)
    else:
        suffix = ".bat" if replacement == "different_extension" else ".txt"
        target = tmp_path / ("replacement" + suffix)
        target.write_bytes(b"replacement")
        _replace_with_symlink(path, target)
    listing = client.get("/api/core/sessions/s/attachments")
    assert listing.status_code == 200, listing.text
    assert listing.json()["attachments"][0]["path"] == item["path"]
    preview = client.get(f"/api/core/attachments/{item['id']}/preview")
    assert preview.status_code == 200, preview.text
    assert preview.json()["path"] == item["path"]
    if replacement in {"directory", "loop"}:
        assert preview.json()["error_code"] == ("file_missing" if replacement == "directory" else "file_unreadable")
    result = client.post(f"/api/core/attachments/{item['id']}/open")
    expected = {"directory": 404, "loop": 400, "different_extension": 400, "same_extension": 200}
    assert result.status_code == expected[replacement], result.text
    assert opened == ([target.resolve()] if replacement == "same_extension" else [])

def test_reference_symlink_loop_is_a_client_error(client, tmp_path):
    path = tmp_path / "loop.txt"
    path.write_text("temporary")
    _replace_with_symlink(path, path)
    response = client.post("/api/core/sessions/s/attachments/reference", json={"path": str(path)})
    assert response.status_code == 400, response.text
