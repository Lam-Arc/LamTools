from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from lamtools_core.app.http_agent_app import create_core_agent_http_app
from test_core_http_agent_app import _write_jsonc_config


@pytest.fixture
def core(tmp_path, isolated_config_root, monkeypatch):
    _write_jsonc_config(isolated_config_root)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    opened = []
    monkeypatch.setattr("lamtools_core.attachment.service.open_with_default_app", opened.append)
    app = create_core_agent_http_app(
        model_id="model-record", core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data", work_root=workspace,
    )
    with TestClient(app) as client:
        yield client, opened


def upload(client, session, name, content, mime):
    response = client.post(f"/api/core/sessions/{session}/attachments",
                           files={"file": (name, content, mime)})
    assert response.status_code == 200, response.text
    return response.json()


def endpoint(record, action):
    return f"/api/core/attachments/{record['id']}/{action}"


def test_same_pdf_bytes_with_different_extensions_keep_correct_file_type(core):
    client, opened = core
    output = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.write(output)
    data = output.getvalue()
    raw = upload(client, "session-a", "download.bin", data, "application/octet-stream")
    pdf = upload(client, "session-b", "document.pdf", data, "application/pdf")
    assert pdf["metadata"]["sha256"] == raw["metadata"]["sha256"]
    assert Path(pdf["path"]).suffix == ".pdf"
    assert Path(raw["path"]).suffix == ".bin"
    assert client.post(endpoint(pdf, "open")).status_code == 200
    assert opened == [Path(pdf["path"])]
    for attachment in (raw, pdf):
        assert client.get(endpoint(attachment, "download")).content == data


def test_dedupe_does_not_confuse_text_and_script_open(core):
    client, opened = core
    data = b"ordinary harmless text"
    script = upload(client, "session-a", "example.bat", data, "text/plain")
    text = upload(client, "session-b", "example.txt", data, "text/plain")
    assert client.post(endpoint(text, "open")).status_code == 200
    assert opened == [Path(text["path"])]
    assert client.post(endpoint(script, "open")).status_code == 400
    assert len(opened) == 1


def test_text_first_does_not_allow_script_open(core):
    client, opened = core
    data = b"ordinary harmless text"
    text = upload(client, "session-a", "example.txt", data, "text/plain")
    script = upload(client, "session-b", "example.bat", data, "text/plain")
    assert client.post(endpoint(script, "open")).status_code == 400
    assert opened == []
    assert client.post(endpoint(text, "open")).status_code == 200


def test_matching_extensions_still_dedupe_across_sessions(core):
    client, opened = core
    data = b"the same document"
    a = upload(client, "session-a", "one.txt", data, "text/plain")
    b = upload(client, "session-b", "two.TXT", data, "text/plain")
    assert a["path"] == b["path"]
    assert a["id"] != b["id"]
    assert client.post(endpoint(b, "open")).status_code == 200
    assert opened == [Path(a["path"])]
def test_legacy_mismatched_storage_path_remains_downloadable(core, tmp_path):
    import sqlite3

    client, opened = core
    data = b"legacy document bytes"
    attachment = upload(client, "session-a", "download.bin", data, "application/octet-stream")
    # Reproduce a pre-fix record: the logical extension differs from the
    # physical path, while the original bytes are still present.
    with sqlite3.connect(tmp_path / "core.db") as db:
        db.execute("UPDATE core_attachments SET filename=?, mime_type=? WHERE id=?",
                   ("legacy.txt", "text/plain", attachment["id"]))
    response = client.post(endpoint(attachment, "open"))
    assert response.status_code == 400
    assert "download" in response.json()["detail"].lower()
    assert opened == []
    assert client.get(endpoint(attachment, "download")).content == data
    assert Path(attachment["path"]).read_bytes() == data
