from __future__ import annotations

import json

import pytest

from lamtools_core.app.base_agent import CoreBaseAgentKit
from lamtools_core.llm import ChatMessage, TAIL_SYSTEM_MESSAGE_MARKER
from lamtools_core.mem import library as memory
from lamtools_core.mem import settings
from lamtools_core.prompt import PromptContext
from lamtools_core.prompt.movable import MOVABLE_CONTEXT_NOTICE_KEY
from test_movable_system_context import _make_kit, _state


def _kit(monkeypatch, root):
    kit = _make_kit(monkeypatch, root, parts=[])
    monkeypatch.setattr(kit, "_build_project_context_parts", CoreBaseAgentKit._build_project_context_parts.__get__(kit))
    return kit


async def _model_view(kit, state, history=()):
    request = await kit.build_model_request(state, PromptContext(session_id=state.session_id, history=list(history)))
    return str(request.messages[0].content), "\n".join(str(message.content) for message in request.messages)


@pytest.mark.asyncio
async def test_background_memory_is_frozen_through_steps_compaction_and_resume(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "memory_enabled", lambda: True)
    root = tmp_path / "project"
    root.mkdir()
    kit = _kit(monkeypatch, root)
    state = _state(root, turn_id="first")
    memory.write_core_document("project", root, "known-project-memory-before")
    memory.write_memory("project", root, "prior-note.md", "already documented")
    first, _ = await _model_view(kit, state)

    memory.write_core_document("project", root, "background-project-memory-next")
    memory.write_memory("project", root, "dream-note.md", "background note")
    state.metadata = json.loads(json.dumps(state.metadata))
    resumed_kit = _kit(monkeypatch, root)
    subsequent, text = await _model_view(resumed_kit, state)
    assert subsequent == first
    assert "known-project-memory-before" in text
    assert "background-project-memory-next" not in text
    assert "dream-note.md" not in text

    resumed_kit.rebuild_movable_system_context(state)
    _, compacted = await _model_view(resumed_kit, state)
    assert "known-project-memory-before" in compacted
    assert "background-project-memory-next" not in compacted
    assert "dream-note.md" not in compacted

    state.metadata["turn_id"] = "next"
    next_head, next_text = await _model_view(resumed_kit, state)
    assert "background-project-memory-next" in next_text
    assert "dream-note.md" in next_text
    assert "known-project-memory-before" not in next_text
    state.metadata["turn_id"] = "unchanged"
    assert (await _model_view(resumed_kit, state))[0] == next_head


@pytest.mark.asyncio
async def test_explicit_delete_invalidates_only_affected_scope_without_live_background_refresh(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "memory_enabled", lambda: True)
    root = tmp_path / "project"
    root.mkdir()
    kit = _kit(monkeypatch, root)
    state = _state(root)
    memory.write_core_document("global", None, "retained-global-context-fixture")
    memory.write_core_document("project", root, "old-private-project-context-fixture")
    memory.write_memory("project", root, "deleted-note.md", "note-private-content-fixture")
    assert "deleted-note.md" in (await _model_view(kit, state))[1]

    memory.write_core_document("project", root, "deferred-project-core-after-delete")
    memory.delete_memory("project", root, "deleted-note.md")
    _, text = await _model_view(kit, state)
    assert "retained-global-context-fixture" in text
    assert "old-private-project-context-fixture" not in text
    assert "deferred-project-core-after-delete" not in text
    assert "deleted-note.md" not in text

    state.metadata["turn_id"] = "next"
    _, text = await _model_view(kit, state)
    assert "deferred-project-core-after-delete" in text and "deleted-note.md" not in text
    memory.clear_core_document("project", root)
    assert "deferred-project-core-after-delete" not in (await _model_view(kit, state))[1]


@pytest.mark.asyncio
async def test_switch_off_does_not_resend_legacy_automatic_memory_notices(monkeypatch, tmp_path):
    enabled = True
    monkeypatch.setattr(settings, "memory_enabled", lambda: enabled)
    root = tmp_path / "project"
    root.mkdir()
    kit = _kit(monkeypatch, root)
    state = _state(root)
    memory.write_core_document("project", root, "auto-context-to-disable")
    memory.write_memory("project", root, "index-to-disable.md", "index description")
    assert "auto-context-to-disable" in (await _model_view(kit, state))[1]

    history = [
        ChatMessage(role="system", content='[System context update]\nSystem message "PROJECT_MEMORY_CORE.md" are changed, now:\nlegacy-memory-notice-to-disable', metadata={"turn_id": "turn-0", "key": MOVABLE_CONTEXT_NOTICE_KEY, TAIL_SYSTEM_MESSAGE_MARKER: True}),
        ChatMessage(role="system", content='[System context update]\nSystem message "AGENTS.md" are changed, now:\nordinary-instructions-kept', metadata={"turn_id": "turn-0", "key": MOVABLE_CONTEXT_NOTICE_KEY, TAIL_SYSTEM_MESSAGE_MARKER: True}),
    ]
    enabled = False
    _, disabled = await _model_view(kit, state, history)
    assert "auto-context-to-disable" not in disabled
    assert "index-to-disable.md" not in disabled
    assert "legacy-memory-notice-to-disable" not in disabled
    assert "ordinary-instructions-kept" in disabled
    assert memory.read_core_document("project", root) == "auto-context-to-disable"
