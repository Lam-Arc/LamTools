from __future__ import annotations

import json

from lamtools_core.app.project_context import ProjectContextLoader, resolve_context_source


def test_workspace_context_resolver_selects_only_its_own_files(tmp_path):
    work = tmp_path / "workspace"
    work.mkdir()
    source = work / "context.md"
    source.write_text("ordinary workspace context", encoding="utf-8")
    sibling = tmp_path / "other-workspace" / "context.md"

    assert resolve_context_source(work, "context.md") == source.resolve()
    assert resolve_context_source(work, str(sibling)) is None
    assert resolve_context_source(work, "") is None


def test_config_keeps_local_sources_and_explicit_global_document_separate(tmp_path, isolated_config_root):
    isolated_config_root.mkdir(parents=True, exist_ok=True)
    work = tmp_path / "workspace"
    work.mkdir()
    local = work / "local.md"
    local.write_text("project fixture", encoding="utf-8")
    global_source = isolated_config_root / "shared-context.md"
    global_source.write_text("global fixture", encoding="utf-8")
    (isolated_config_root / "load_context.jsonc").write_text(json.dumps({
        "addition": [{"name": str(global_source), "kind": "context"}],
    }), encoding="utf-8")
    (work / "load_context.jsonc").write_text(json.dumps({
        "addition": [{"name": "local.md"}],
    }), encoding="utf-8")

    files = ProjectContextLoader().load(work, include_memory=False)
    assert {item.content for item in files} == {"global fixture", "project fixture"}
    assert {item.path for item in files} == {global_source.resolve(), local.resolve()}
