from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lamtools_core.attachment.files import safe_filename
from lamtools_core.artifact.store import _safe_upload_name, UPLOAD_DIRNAME
from lamtools_core.app.http_agent_app import create_core_agent_http_app
from test_core_http_agent_app import _write_jsonc_config


@pytest.mark.parametrize("name, expected", [
    ("CON.txt", "_CON.txt"),
    ("aux.jpg", "_aux.jpg"),
    ("LPT1.md", "_LPT1.md"),
    ("COM\u00b9.txt", "_COM\u00b9.txt"),
    ("report.txt", "report.txt"),
    ("CONFERENCE.txt", "CONFERENCE.txt"),
])
def test_attachment_filename_is_portable(name, expected):
    assert safe_filename(name) == expected


@pytest.mark.skipif(__import__("os").name != "nt", reason="Windows filename contract")
@pytest.mark.parametrize("name, expected", [
    ("report?.txt", "report_.txt"),
    ("CON.txt", "_CON.txt"),
    (".env", ".env"),
    ("report.", "report"),
    ("report.txt", "report.txt"),
])
def test_windows_project_upload_name(name, expected):
    assert _safe_upload_name(name) == expected


@pytest.mark.skipif(__import__("os").name != "nt", reason="Windows file API acceptance")
def test_mobile_compatible_names_upload_via_actual_core(tmp_path, isolated_config_root):
    _write_jsonc_config(isolated_config_root)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    app = create_core_agent_http_app(
        model_id="model-record", core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data", work_root=workspace,
    )
    with TestClient(app) as client:
        project = client.post("/api/core/projects", json={"name": "Mobile upload", "work_root": str(workspace)})
        assert project.status_code == 200, project.text
        project_id = project.json()["project"]["id"]
        url = f"/api/core/projects/{project_id}/artifacts"
        for name, expected, content in [
            ("report?.txt", "report_.txt", b"first phone file"),
            ("report*.txt", "report_ (2).txt", b"second phone file"),
            (".env", ".env", b"ordinary hidden file"),
        ]:
            response = client.post(url, files={"file": (name, content, "text/plain")})
            assert response.status_code == 200, response.text
            assert response.json()["name"] == expected
            assert (workspace / UPLOAD_DIRNAME / expected).read_bytes() == content
        # Reserved names must never reach the Windows device namespace.
        # Verify the sanitizer before making the actual upload call.
        assert safe_filename("CON.txt") == "_CON.txt"
        response = client.post("/api/core/sessions/thread-portable/attachments",
                               files={"file": ("CON.txt", b"attachment", "text/plain")})
        assert response.status_code == 200, response.text
        attachment = response.json()
        assert attachment["filename"] == "_CON.txt"
        assert client.get(f"/api/core/attachments/{attachment['id']}/download").content == b"attachment"
