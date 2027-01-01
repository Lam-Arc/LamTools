"""Memory maintenance must not replay a draft superseded by the user."""
from __future__ import annotations

import asyncio
import json

import pytest

from lamtools_core.llm import LLMResponse
from lamtools_core.mem import library, dreaming


class WaitingModel:
    def __init__(self):
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.requests = []

    async def complete(self, request):
        self.requests.append(request)
        self.started.set()
        await self.release.wait()
        return LLMResponse(content=json.dumps({
            "project": {"core": "Synthetic new background memory"}
        }))


def _start(work, model):
    return asyncio.create_task(dreaming.dream_session(
        llm_client=model, model_id="synthetic-model", work_root=work,
        session_id="synthetic",
        turns=[{"seq": 2, "prompt": "A finished synthetic request", "response": "Its durable answer"}],
        force=True,
    ))


@pytest.mark.asyncio
@pytest.mark.parametrize("mutation", ["edit", "clear"])
async def test_manual_core_change_discards_only_stale_rewrite(tmp_path, mutation):
    work = tmp_path / "workspace"
    work.mkdir()
    library.write_core_document("project", work, "Original synthetic core")
    model = WaitingModel()
    job = _start(work, model)
    try:
        await asyncio.wait_for(model.started.wait(), timeout=2)
        if mutation == "clear":
            library.clear_core_document("project", work)
            expected = ""
        else:
            expected = "User edited synthetic core"
            library.write_core_document("project", work, expected)
    finally:
        model.release.set()
        result = await asyncio.wait_for(job, timeout=2)
    assert result["status"] == "applied", result
    assert not result["written"]
    assert library.read_core_document("project", work) == expected
    state = dreaming.load_state("project", work)
    assert state["last_error"] == ""
    assert state["sessions"]["synthetic"]["last_seq"] == 2
    retry = WaitingModel()
    retry.release.set()
    repeated = await _start(work, retry)
    assert repeated["status"] == "skipped"
    assert not retry.requests
    assert library.read_core_document("project", work) == expected


def test_dream_preserves_other_valid_results_when_core_rewrite_is_stale(tmp_path):
    work = tmp_path / "workspace"
    work.mkdir()
    library.write_core_document("project", work, "Current synthetic text")
    result = dreaming.apply_dream_output(
        work_root=work,
        output={"project": {
            "core": "Stale draft",
            "memories": [{"path": "notes/new.md", "content": "# Independent synthetic note"}],
        }},
        core_before={"global": "", "project": "Old synthetic text"},
    )
    assert result == [{"scope": "project", "path": "notes/new.md"}]
    assert library.read_core_document("project", work) == "Current synthetic text"
    assert "Independent synthetic note" in library.read_memory("project", work, "notes/new.md")


def test_dream_does_not_mistake_other_write_conflicts_for_stale_documents(tmp_path, monkeypatch):
    work = tmp_path / "workspace"
    work.mkdir()
    def busy(*args, **kwargs):
        raise library.MemoryConflictError("Synthetic write lock held")
    monkeypatch.setattr(library, "write_core_document", busy)
    with pytest.raises(library.MemoryConflictError, match="write lock"):
        dreaming.apply_dream_output(
            work_root=work,
            output={"project": {"core": "New draft"}},
            core_before={"global": "", "project": ""},
        )
