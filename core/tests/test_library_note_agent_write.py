from lamtools_core.app.operation_catalog import OperationCatalog
from lamtools_core.library.operations import register_library_operations
from lamtools_core.library.service import LibraryFileService
from lamtools_core.library.tools import LIBRARY_NOTE_SAVE_TOOL_NAME, library_tool_handlers
from lamtools_core.tool import ToolCall
import pytest


@pytest.mark.asyncio
async def test_note_agent_uses_library_revision_checks(tmp_path):
    root = tmp_path / "vault"
    root.mkdir()
    note = root / "笔记.md"
    note.write_text("# 原文", encoding="utf-8")
    (root / "目录.md").write_text("[笔记](%E7%AC%94%E8%AE%B0.md#原文)\n`[假链接](笔记.md)`", encoding="utf-8")
    operations = OperationCatalog()
    class EmptyAssets:
        async def touch_path(self, path, *, create):
            assert not create
            return None

    register_library_operations(operations, service=LibraryFileService(EmptyAssets(), None))

    async def execute(name, payload, metadata):
        return await operations.execute(name, payload, metadata=metadata)

    handlers = library_tool_handlers(execute)
    scope = {"root": str(root), "path": note.name}
    read = await handlers["library_files"](ToolCall(id="r", name="library_files", arguments={**scope, "action": "read_note"}))
    assert read.status == "ok"
    assert "# 原文" in read.content
    assert read.metadata["backlinks"] == [{"path": "目录.md", "name": "目录"}]
    revision = read.metadata["revision"]
    save = handlers[LIBRARY_NOTE_SAVE_TOOL_NAME]
    assert (await save(ToolCall(id="w", name=LIBRARY_NOTE_SAVE_TOOL_NAME, arguments={**scope, "revision": revision, "content": "# 新稿"}))).status == "ok"
    assert note.read_text(encoding="utf-8") == "# 新稿"
    assert (await save(ToolCall(id="s", name=LIBRARY_NOTE_SAVE_TOOL_NAME, arguments={**scope, "revision": revision, "content": "# 旧版本覆盖"}))).status == "failed"
    assert note.read_text(encoding="utf-8") == "# 新稿"
