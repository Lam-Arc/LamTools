from pathlib import Path

import pytest

from lamtools_core.library.everything import FileHit, SearchPage
from lamtools_core.library.service import LibraryFileService
from lamtools_core.artifact.seed import load_manifest, verify_asset


class PagedProvider:
    def __init__(self, hits):
        self.hits = hits

    def search(self, spec):
        page_size = min(2, spec.limit)
        hits = self.hits[spec.offset:spec.offset + page_size]
        return SearchPage(hits, len(self.hits), spec.offset, page_size, 0, spec.query)


class SavedAssets:
    async def has_matching_search_metadata(self, tags, rating_min, favorite_only):
        return bool(tags) or bool(rating_min) or favorite_only

    async def assets_for_paths(self, paths):
        return {
            path: {"asset_id": path, "tags": ["poster"], "rating": 5, "favorite": True}
            for path in paths if path.endswith(("3.png", "5.png"))
        }


@pytest.mark.asyncio
async def test_filters_and_pagination_apply_to_the_complete_search():
    # user:“那你就去完成”+(资产筛选在搜索和智能集合里都能找到后续页的匹配项)。
    hits = [FileHit(f"poster{i}.png", f"poster{i}.png", "", 1, "", "", "png", "", False)
            for i in range(6)]
    service = LibraryFileService(SavedAssets(), PagedProvider(hits))
    query = {"query": "poster", "tags": ["poster"], "rating_min": 5}
    first = await service.search({**query, "limit": 1})
    assert [item["name"] for item in first["items"]] == ["poster3.png"]
    assert first["has_more"] is True
    last = await service._evaluate_smart(query, limit=1, offset=1)
    assert [item["name"] for item in last["items"]] == ["poster5.png"]
    assert last["total"] == 2
    ordinary = await service._evaluate_smart({"query": "poster", "limit": 1}, limit=2, offset=2)
    assert [item["name"] for item in ordinary["items"]] == ["poster2.png", "poster3.png"]
    assert ordinary["total"] == 6


def test_library_manifest_contains_only_valid_entries():
    # user:“那你就去完成”+(真实清单里的素材能直接入库并提供有效入口)。
    repo = Path(__file__).resolve().parents[2]
    manifest = load_manifest(repo / "scripts/library-seed.json")
    invalid = {
        item["file"]: errors
        for item in manifest["assets"]
        if (errors := verify_asset(repo, item, manifest["aliases"])[1])
    }
    assert invalid == {}


def test_markdown_vault_lists_existing_empty_folders_for_new_notes(tmp_path):
    from lamtools_core.library.notes import MarkdownVault

    (tmp_path / "empty" / "nested").mkdir(parents=True)
    (tmp_path / ".private").mkdir()
    vault = MarkdownVault()
    assert vault.list_notes(str(tmp_path))["folders"] == ["empty", "empty/nested"]

    vault.save(str(tmp_path), "empty/nested/idea.md", "# Idea", "")
    assert vault.list_notes(str(tmp_path), "Idea")["notes"] == [{"path": "empty/nested/idea.md", "name": "idea"}]


def test_markdown_vault_browses_original_notes_and_files(tmp_path):
    # user:“吃掉Obsidian 和 everything 以及文件资源管理器它们的能力”+(库在原目录读写 Markdown，解析双链和本地附件)。
    from lamtools_core.library.notes import MarkdownVault

    folder = tmp_path / "materials"
    folder.mkdir()
    (folder / "图.png").write_bytes(b"attachment")
    (folder / "Glossary.md").write_text("# Glossary", encoding="utf-8")
    (tmp_path / "Plan.md").write_text(
        "# Plan\n[[materials/Glossary|词汇]] [[materials/图.png]]\n`[[不存在]]`\n"
        "```md\n[[另一个假链接]]\n```\n", encoding="utf-8",
    )
    vault = MarkdownVault()
    assert {row["path"] for row in vault.list_notes(str(tmp_path), "Gloss")["notes"]} == {"materials/Glossary.md", "Plan.md"}
    plan = vault.read(str(tmp_path), "Plan.md")
    assert [(link["kind"], link["path"]) for link in plan["links"]] == [
        ("note", "materials/Glossary.md"), ("file", str(folder / "图.png")),
    ]
    glossary = vault.read(str(tmp_path), "materials/Glossary.md")
    assert glossary["backlinks"][0]["path"] == "Plan.md"
    assert len(glossary["graph"]["edges"]) == 1
    saved = vault.save(str(tmp_path), "Plan.md", "Edited", plan["revision"])
    assert (tmp_path / "Plan.md").read_text(encoding="utf-8") == "Edited"
    assert saved["revision"] != plan["revision"]
    assert vault.read(str(tmp_path), "materials/Glossary.md")["backlinks"] == []
    with pytest.raises(ValueError, match="修改"):
        vault.save(str(tmp_path), "Plan.md", "stale edit", plan["revision"])
    with pytest.raises(ValueError):
        vault.save(str(tmp_path), "../outside.md", "unauthorized", "")
    with pytest.raises(ValueError):
        vault.save(str(tmp_path), "Plan.md", "duplicate", "")


def test_large_text_preview_reads_only_the_prefix(tmp_path, monkeypatch):
    from lamtools_core.library.service import _MAX_TEXT_BYTES

    path = tmp_path / "large.log"
    path.write_bytes(b"x" * (_MAX_TEXT_BYTES + 5))
    original_open = Path.open

    class TrackingFile:
        def __enter__(self):
            self.handle = original_open(path, "rb")
            return self

        def read(self, size=-1):
            assert size == _MAX_TEXT_BYTES
            return self.handle.read(size)

        def __exit__(self, *_):
            self.handle.close()

    monkeypatch.setattr(Path, "open", lambda *_args, **_kwargs: TrackingFile())
    assert LibraryFileService(None, None)._read_text(str(path), 8) == "xxxxxxxx"


def test_duplicates_require_equal_content_before_labeling_identical(tmp_path):
    # user:“那你就去完成”+(同名和同大小只作线索，完全相同必须比较原文件内容)。
    from lamtools_core.library.duplicates import find_duplicate_groups

    (tmp_path / "other").mkdir()
    (tmp_path / "one.txt").write_bytes(b"hello")
    (tmp_path / "copy.txt").write_bytes(b"hello")
    (tmp_path / "other/one.txt").write_bytes(b"world")
    name_groups = find_duplicate_groups(str(tmp_path), "name")
    assert name_groups[0][0] == "one.txt"
    assert len(name_groups[0][1]) == 2
    assert len(find_duplicate_groups(str(tmp_path), "size")[0][1]) == 3
    exact_group = find_duplicate_groups(str(tmp_path), "content")
    assert len(exact_group) == 1
    assert {Path(path).name for path in exact_group[0][1]} == {"one.txt", "copy.txt"}


def test_windows_drive_root_stays_absolute(tmp_path):
    from lamtools_core.library.identity import normalize_path

    root = Path(tmp_path.anchor)
    assert Path(normalize_path(str(root))).is_absolute()


def test_regex_and_scope_compile_as_everything_filters():
    from lamtools_core.library.everything import EverythingProvider, SearchSpec, compile_query

    assert compile_query(SearchSpec(query="regex:^poster[.]png$", extensions=["png"])) == "regex:^poster[.]png$ ext:png"
    assert compile_query(SearchSpec(scope="E:/photos")) == "*"
    assert compile_query(SearchSpec(kinds=["folder"])) == "*"
    command = EverythingProvider._search_command("es.exe", ["-get-result-count", '"Program Files" ext:exe'])
    assert command == 'es.exe -get-result-count "Program Files" ext:exe'


@pytest.mark.asyncio
async def test_folder_browsing_can_page_beyond_the_initial_entries(tmp_path):
    for name, contents in (("a.txt", b"9" * 9), ("b.txt", b"4" * 4), ("c.txt", b"1")):
        (tmp_path / name).write_bytes(contents)
    service = LibraryFileService(SavedAssets(), None)
    first = await service.browse(str(tmp_path), limit=2, sort="size")
    second = await service.browse(str(tmp_path), limit=2, sort="size", offset=2)
    assert [item["name"] for item in first["entries"]] == ["a.txt", "b.txt"]
    assert first["total"] == 3 and first["truncated"]
    assert [item["name"] for item in second["entries"]] == ["c.txt"]
    assert not second["truncated"]


def test_paste_keeps_same_folder_moves_and_recursive_copies_intact(tmp_path):
    from lamtools_core.library.file_ops import operate

    source = tmp_path / "source"
    source.mkdir()
    document = source / "example.txt"
    document.write_text("keep", encoding="utf-8")
    assert operate("move", paths=[str(document)], target_dir=str(source))["skipped"] == 1
    assert operate("copy", paths=[str(source)], target_dir=str(source / "nested"))["failed"] == 1
    assert not (source / "nested").exists()
    assert document.read_text(encoding="utf-8") == "keep"


@pytest.mark.asyncio
async def test_agent_move_uses_existing_authorization_and_file_operation():
    from lamtools_core.library.tools import library_move_tool_spec, library_tool_handlers
    from lamtools_core.tool import ToolCall
    from lamtools_core.tool.permission import ASK_USER

    spec = library_move_tool_spec()
    assert spec.permission == ASK_USER

    async def execute(name, payload, metadata):
        assert name == "libraryfs.file.operate"
        assert payload == {"op": "move", "paths": ["E:/old.txt"], "target_dir": "E:/folder", "conflict": "rename"}
        return {"ok": 1, "failed": 0, "items": []}

    result = await library_tool_handlers(execute)[spec.name](ToolCall(
        id="move", name=spec.name, arguments={"paths": ["E:/old.txt"], "target_dir": "E:/folder"},
    ))
    assert result.status == "ok"


@pytest.mark.asyncio
async def test_link_to_managed_file_uses_current_identity_after_rename(tmp_path):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from lamtools_core.app.core_db import CoreDbBase
    from lamtools_core.library.store import FileAssetStore

    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'library.db').as_posix()}")
    try:
        async with engine.begin() as db:
            await db.run_sync(CoreDbBase.metadata.create_all)
        store = FileAssetStore(async_sessionmaker(engine, expire_on_commit=False))
        service = LibraryFileService(store, None)
        path = tmp_path / "original.txt"
        path.write_text("hello", encoding="utf-8")
        asset_id = await service.create_file_link(str(path))
        note = await service.save_note(str(tmp_path), "Note.md", f"[[asset:{asset_id}|source]]", "")
        assert note["path"] == "Note.md"
        await service.operate({"op": "rename", "paths": [str(path)], "new_name": "renamed.txt"})
        result = await service.read_note(str(tmp_path), "Note.md")
        assert result["links"][0]["path"] == str(tmp_path / "renamed.txt")
        assert result["links"][0]["kind"] == "file"
    finally:
        await engine.dispose()


def test_library_notes_rpc_and_media_range_share_the_live_backend(tmp_path):
    from fastapi.testclient import TestClient
    from lamtools_core.app.http_agent_app import create_core_agent_http_app
    from tests.test_core_http_agent_app import _initialize_websocket, _receive_rpc_response

    app = create_core_agent_http_app(
        core_db=tmp_path / "core.db", data_dir=tmp_path / "data", work_root=tmp_path,
    )
    with TestClient(app) as client, client.websocket_connect("/api/core/app-server") as websocket:
        _initialize_websocket(websocket)
        websocket.send_json({"id": 3, "method": "libraryfs.notes.save", "params": {
            "root": str(tmp_path), "path": "Original.md", "content": "# First note", "revision": "",
        }})
        assert _receive_rpc_response(websocket, 3)["result"]["revision"]
        websocket.send_json({"id": 4, "method": "libraryfs.notes.read", "params": {
            "root": str(tmp_path), "path": "Original.md",
        }})
        assert _receive_rpc_response(websocket, 4)["result"]["content"] == "# First note"
        response = client.get("/api/core/library/raw", params={"path": str(tmp_path / "Original.md")},
                              headers={"Range": "bytes=2-6"})
        assert response.status_code == 206
        assert response.content == b"First"


def test_library_move_race_is_reported_and_original_asset_stays_linked(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from lamtools_core.app.http_agent_app import create_core_agent_http_app
    from lamtools_core.library import file_ops
    from tests.test_core_http_agent_app import _initialize_websocket, _receive_rpc_response

    source = tmp_path / "origin" / "notes.txt"
    target = tmp_path / "destination" / source.name
    source.parent.mkdir()
    target.parent.mkdir()
    source.write_bytes(b"personal notes")
    resolve = file_ops.resolve_conflict

    def concurrent_writer(path, policy):
        final, decision = resolve(path, policy)
        assert final == target
        target.write_bytes(b"other writer")
        return final, decision

    monkeypatch.setattr(file_ops, "resolve_conflict", concurrent_writer)
    app = create_core_agent_http_app(
        core_db=tmp_path / "core.db", data_dir=tmp_path / "data", work_root=tmp_path,
    )
    with TestClient(app) as client, client.websocket_connect("/api/core/app-server") as ws:
        _initialize_websocket(ws)
        ws.send_json({"id":3,"method":"libraryfs.asset.update","params":{
            "path":str(source),"favorite":True,"rating":5,
        }})
        original = _receive_rpc_response(ws,3)["result"]["asset"]
        ws.send_json({"id":4,"method":"libraryfs.file.operate","params":{
            "op":"move","paths":[str(source)],"target_dir":str(target.parent),"conflict":"rename",
        }})
        outcome = _receive_rpc_response(ws,4)["result"]
        assert outcome["failed"] == 1 and outcome["ok"] == 0
        assert source.read_bytes() == b"personal notes"
        assert target.read_bytes() == b"other writer"
        ws.send_json({"id":5,"method":"libraryfs.asset.get","params":{"path":str(source)}})
        after = _receive_rpc_response(ws,5)["result"]["asset"]
        assert after["asset_id"] == original["asset_id"]
        assert after["favorite"] and after["rating"] == 5
