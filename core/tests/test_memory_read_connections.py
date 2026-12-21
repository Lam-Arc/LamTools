import pytest

from lamtools_core import mem as memory
from lamtools_core.app.http_agent_app import _register_memory_operations
from lamtools_core.app.operation_catalog import OperationCatalog


@pytest.mark.asyncio
async def test_memory_connections_use_the_selected_scope_and_resolve_backlinks(tmp_path):
    # user:“记忆重视联结/易读摘要”+(文件双链可双向查看，原有读取接口仍返回完整正文)。
    catalog = OperationCatalog()
    _register_memory_operations(catalog)
    project = tmp_path / "project"
    project.mkdir()
    args = {"scope": "project", "work_root": str(project)}
    memory.write_core_document("project", project, "核心事实连接到 [[记录/选择]]。")
    memory.write_memory("project", project, "记录/选择.md", "参见 [[约束|环境限制]]。\n`[[伪链接]]`")
    memory.write_memory("project", project, "记录/约束.md", "随项目保存的约束。")

    read = await catalog.execute("memory.read", {**args, "path": "记录/选择.md", "include_links": True})
    assert read.status == "ok"
    assert read.payload["links"] == [{"target": "约束", "label": "环境限制", "kind": "note", "path": "记录/约束.md"}]
    assert read.payload["backlinks"] == [{"path": "memory.md", "name": "memory"}]
    assert "`[[伪链接]]`" in read.payload["content"]

    core = await catalog.execute("memory.core.get", {**args, "include_links": True})
    assert core.payload["links"][0]["path"] == "记录/选择.md"
    assert core.payload["versions"] == []

    legacy = await catalog.execute("memory.read", {**args, "path": "记录/选择.md"})
    assert "links" not in legacy.payload
