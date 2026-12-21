from zipfile import ZipFile

import pytest

from lamtools_core.library.service import LibraryFileService


class EmptyStore:
    async def touch_path(self, path, *, create):
        return None


@pytest.mark.asyncio
async def test_previews_tables_archives_and_text_named_without_extension(tmp_path):
    # user:“各类文件均能易用且美观的预览或编辑了吗”+(表格保留结构，压缩包浏览目录，无后缀文本也可读)。
    service = LibraryFileService(EmptyStore(), None)
    table = tmp_path / "Sheet.csv"
    table.write_text('名称,备注\n一,"含,逗号"\n', encoding="utf-8-sig")
    result = await service.preview(str(table), view="table")
    assert result["rows"] == [["名称", "备注"], ["一", "含,逗号"]]
    assert result["text_editable"]
    archive = tmp_path / "Folder.zip"
    with ZipFile(archive, "w") as bundle:
        bundle.writestr("folder/one.txt", "hello")
    result = await service.preview(str(archive), view="archive")
    assert result["entries"] == [{"name": "folder/one.txt", "size": 5, "is_dir": False}]
    file = tmp_path / "Dockerfile"
    file.write_text("FROM scratch", encoding="utf-8")
    assert (await service.preview(str(file), view="text"))["text"] == "FROM scratch"
    file.write_bytes(b"binary\x00data")
    assert (await service.preview(str(file), view="text"))["text_editable"] is False
    file.write_text("中文", encoding="utf-16")
    result = await service.preview(str(file), view="text")
    assert result["text"] == "中文"
    assert result["text_editable"] is False
    assert result["text_encoding"] == "UTF-16"


@pytest.mark.asyncio
async def test_office_metadata_does_not_parse_the_document(tmp_path, monkeypatch):
    service = LibraryFileService(EmptyStore(), None)
    path = tmp_path / "Budget.xlsm"
    path.write_bytes(b"x")
    monkeypatch.setattr(service, "_read_office_text", lambda _: pytest.fail("Office 一次只加载一种预览"))
    result = await service.preview(str(path), view="metadata")
    assert result["extension"] == "xlsm"
    assert result["text"] == ""


def test_pdf_range_can_be_verified_in_the_desktop_webview(tmp_path):
    from fastapi.testclient import TestClient
    from lamtools_core.app.http_agent_app import create_core_agent_http_app

    path = tmp_path / "sample.pdf"
    path.write_bytes(b"%PDF-1.7")
    app = create_core_agent_http_app(core_db=tmp_path / "core.db", data_dir=tmp_path / "data", work_root=tmp_path)
    with TestClient(app) as client:
        response = client.get("/api/core/library/raw", params={"path": str(path)}, headers={
            "Range": "bytes=0-3", "Origin": "http://tauri.localhost",
        })
    assert response.status_code == 206
    assert response.content == b"%PDF"
    assert response.headers["content-range"] == "bytes 0-3/8"
    assert "content-range" in response.headers["access-control-expose-headers"].lower()
