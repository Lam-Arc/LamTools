"""(根目录按需带真实容量和默认工作目录)。"""
import base64
from io import BytesIO
from pathlib import Path
import os
import shutil
import sys

import pytest
from PIL import Image

from lamtools_core.app.operation_catalog import OperationCatalog
from lamtools_core.library.operations import build_library_service, register_library_operations


@pytest.mark.asyncio
async def test_home_capacity_is_opt_in_and_uses_the_resolved_project(tmp_path, monkeypatch):
    default = tmp_path / "My Workspace"
    default.mkdir()
    service = build_library_service(session_factory=None, data_dir=str(tmp_path), work_root=str(default))
    catalog = OperationCatalog()
    register_library_operations(catalog, service=service)
    root = str(Path(tmp_path).anchor)
    records = [
        {"path": root, "name": "Local", "kind": "drive"},
        {"path": str(tmp_path), "name": "Place", "kind": "place"},
    ]
    monkeypatch.setattr(service, "_list_roots", lambda: [r.copy() for r in records])
    assert (await catalog.execute("libraryfs.roots", {})).payload == {"roots": records}
    view = (await catalog.execute("libraryfs.roots", {"include_home": True})).payload
    assert view["default_project"] == str(default)
    total, _, _ = shutil.disk_usage(root)
    assert view["roots"][0]["total_bytes"] == total
    assert 0 <= view["roots"][0]["free_bytes"] <= total
    assert view["roots"][1] == records[1]
    default.rmdir()
    assert not (await service.roots(include_home=True)).get("default_project")
    assert not default.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows resources")
@pytest.mark.asyncio
async def test_resource_icons_respect_the_local_boundary_and_fallback(tmp_path, monkeypatch):
    source = tmp_path / "sample.EXE"
    shutil.copyfile(sys.executable, source)
    empty = tmp_path / "no-resource.exe"
    empty.write_bytes(b"not a program")
    fake = tmp_path / "directory.exe"
    fake.mkdir()
    service = build_library_service(session_factory=None, data_dir=str(tmp_path))
    monkeypatch.setattr(os, "startfile", lambda *a, **k: pytest.fail("must not launch"))
    result = (await service.thumbs([str(source), str(empty), str(fake)]))["items"]
    with Image.open(BytesIO(base64.b64decode(result[0]["data"]))) as image:
        assert image.size == (48, 48)
        assert image.getchannel("A").getextrema() == (0, 255)
    assert not result[1]["data"] and not result[2]["data"]
    from lamtools_core.library.native_icons import local_icon_source
    assert not local_icon_source(r"\\example.invalid\share\sample.exe")
    assert not local_icon_source(r"\\?\GLOBALROOT\Device\Example\sample.exe")
    assert not local_icon_source("relative.exe")
    assert local_icon_source(str(source))


@pytest.mark.asyncio
async def test_drive_types_and_unavailable_media_have_no_invented_size(tmp_path, monkeypatch):
    from lamtools_core.library import service as module

    service = build_library_service(session_factory=None, data_dir=str(tmp_path))
    records = [{"path": str(Path(tmp_path).anchor), "name": "Sample", "kind": "drive"}]
    monkeypatch.setattr(service, "_list_roots", lambda: records)
    monkeypatch.setattr(module, "drive_type", lambda path: "optical")
    monkeypatch.setattr(shutil, "disk_usage", lambda path: pytest.fail("Do not access unmounted optical media"))
    view = await service.roots(include_home=True)
    assert view["roots"][0]["drive_type"] == "optical"
    assert "total_bytes" not in view["roots"][0]
    assert (await service.roots()) == {"roots": records}
