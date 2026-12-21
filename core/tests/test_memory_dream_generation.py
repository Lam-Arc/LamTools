"""Generation fence for the one active memory-maintenance pipeline."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from lamtools_core.config.operations import build_config_operation_catalog
from lamtools_core.llm import LLMResponse
from lamtools_core.mem import library, dreaming, settings


class WaitingModel:
    def __init__(self, *, fail=False):
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.requests = []
        self.fail = fail

    async def complete(self, request):
        self.requests.append(request)
        self.started.set()
        await self.release.wait()
        if self.fail:
            raise RuntimeError("synthetic provider failure")
        return LLMResponse(content=json.dumps({"project": {"core": "Synthetic new background memory"}}))


async def _setting(catalog, enabled, **extras):
    result = await catalog.execute(
        "settings.update", {"namespace": "core.memory", "value": {**extras, "enabled": enabled}},
    )
    assert result.status == "ok"
    assert result.payload["value"]["enabled"] is enabled
    return result.payload["value"]


def _start(work: Path, model, seq=2):
    return asyncio.create_task(dreaming.dream_session(
        llm_client=model, model_id="synthetic-model", work_root=work, session_id="synthetic",
        turns=[{"seq": seq, "prompt": "A fully finished synthetic request", "response": "Its durable answer"}],
        force=True,
    ))


@pytest.mark.asyncio
@pytest.mark.parametrize("writer", ["direct", "rpc"])
@pytest.mark.parametrize("provider_failure", [False, True])
async def test_off_then_on_retires_the_same_old_pass(tmp_path, writer, provider_failure):
    work = tmp_path / "synthetic-work"
    work.mkdir()
    catalog = build_config_operation_catalog()
    await _setting(catalog, True, untouched="synthetic preserved setting")
    model = WaitingModel(fail=provider_failure)
    job = _start(work, model)
    try:
        await asyncio.wait_for(model.started.wait(), timeout=2)
        if writer == "rpc":
            await _setting(catalog, False)
            await _setting(catalog, True)
        else:
            settings.set_memory_enabled(False)
            settings.set_memory_enabled(True)
        assert not job.done()
    finally:
        model.release.set()
        result = await asyncio.wait_for(job, timeout=2)
    assert result["status"] == "skipped"
    assert settings.memory_settings()["untouched"] == "synthetic preserved setting"
    assert result["model_attempted"] is True
    assert result["written"] == []
    assert len(model.requests) == 1
    assert library.read_core_document("project", work) == ""
    state = dreaming.load_state("project", work)
    assert state["sessions"] == {}
    assert state["last_dream_at"] == ""
    assert state["last_error"] == ""

    current = WaitingModel()
    current.release.set()
    result = await asyncio.wait_for(_start(work, current), timeout=2)
    assert result["status"] == "applied"
    assert len(current.requests) == 1
    assert "Synthetic new background memory" in library.read_core_document("project", work)
    assert dreaming.load_state("project", work)["sessions"]["synthetic"]["last_seq"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("has_completed_turn", [False, True])
async def test_off_then_on_while_loading_commits_never_uses_old_input(
    tmp_path, monkeypatch, has_completed_turn,
):
    work = tmp_path / "synthetic-work"
    work.mkdir()
    active = asyncio.Event()
    release = asyncio.Event()
    model = WaitingModel()
    model.release.set()
    catalog = build_config_operation_catalog()

    async def load_commits(_context, _thread_id, _cursor):
        active.set()
        await release.wait()
        rows = [{"seq": 2, "prompt": "synthetic done", "response": "answer"}] if has_completed_turn else []
        return rows, 2

    monkeypatch.setattr(dreaming, "_committed_delta", load_commits)
    monkeypatch.setattr(dreaming, "_background_model_id", lambda *_: "synthetic-model")
    context = SimpleNamespace(host=SimpleNamespace(llm_client=model, session_store=None))
    job = asyncio.create_task(dreaming.maybe_dream_after_turn(
        context=context, thread_id="synthetic", work_root=str(work), force=True,
    ))
    try:
        await asyncio.wait_for(active.wait(), timeout=2)
        await _setting(catalog, False)
        await _setting(catalog, True)
    finally:
        release.set()
        result = await asyncio.wait_for(job, timeout=2)
    assert result["status"] == "skipped"
    assert not result.get("model_attempted")
    assert model.requests == []
    assert dreaming.load_state("project", work)["sessions"] == {}


@pytest.mark.asyncio
async def test_noop_and_unrelated_save_do_not_discard_current_pass(tmp_path):
    work = tmp_path / "synthetic-work"
    work.mkdir()
    model = WaitingModel()
    job = _start(work, model)
    try:
        await asyncio.wait_for(model.started.wait(), timeout=2)
        catalog = build_config_operation_catalog()
        await _setting(catalog, True, untouched="still current")
        another = await catalog.execute("settings.update", {"namespace": "core.synthetic", "value": {"example": 1}})
        assert another.status == "ok"
    finally:
        model.release.set()
        result = await asyncio.wait_for(job, timeout=2)
    assert result["status"] == "applied"
    assert len(model.requests) == 1
    assert settings.memory_settings() == {"enabled": True, "untouched": "still current"}


@pytest.mark.asyncio
async def test_failed_preference_write_keeps_the_authorized_pass(tmp_path, monkeypatch):
    work = tmp_path / "synthetic-work"
    work.mkdir()
    model = WaitingModel()
    job = _start(work, model)
    try:
        await asyncio.wait_for(model.started.wait(), timeout=2)
        def fail_settings_write(*_args, **_kwargs):
            raise OSError("synthetic preference save failed")
        monkeypatch.setattr(settings, "set_setting", fail_settings_write)
        with pytest.raises(OSError, match="synthetic preference save failed"):
            settings.set_memory_enabled(False)
        assert settings.memory_enabled()
    finally:
        model.release.set()
        result = await asyncio.wait_for(job, timeout=2)
    assert result["status"] == "applied"
    assert len(model.requests) == 1


@pytest.mark.asyncio
async def test_generation_change_before_model_dispatch_never_calls_provider(tmp_path, monkeypatch):
    work = tmp_path / "synthetic-work"
    work.mkdir()
    model = WaitingModel()
    model.release.set()
    original = dreaming.complete_with_retry

    async def change_setting_at_dispatch(client, request, **kwargs):
        settings.set_memory_enabled(False)
        settings.set_memory_enabled(True)
        return await original(client, request, **kwargs)

    monkeypatch.setattr(dreaming, "complete_with_retry", change_setting_at_dispatch)
    result = await asyncio.wait_for(_start(work, model), timeout=2)
    assert result["status"] == "skipped"
    assert not result.get("model_attempted")
    assert model.requests == []
    assert dreaming.load_state("project", work)["sessions"] == {}


@pytest.mark.asyncio
async def test_old_sweep_stops_after_its_session_list_completes(monkeypatch):
    collecting = asyncio.Event()
    release = asyncio.Event()
    visits = []

    async def list_sessions():
        collecting.set()
        await release.wait()
        return [SimpleNamespace(id="synthetic", metadata={}, updated_at="2026-01-01")]

    async def select(**kwargs):
        visits.append(kwargs["thread_id"])
        return {"status": "skipped"}

    monkeypatch.setattr(dreaming, "maybe_dream_after_turn", select)
    context = SimpleNamespace(host=SimpleNamespace(session_store=SimpleNamespace(list=list_sessions)))
    supervisor = dreaming.DreamSupervisor(context=context)
    sweep = asyncio.create_task(supervisor._sweep())
    try:
        await asyncio.wait_for(collecting.wait(), timeout=2)
        settings.set_memory_enabled(False)
        settings.set_memory_enabled(True)
    finally:
        release.set()
        await asyncio.wait_for(sweep, timeout=2)
    assert visits == []
    await supervisor._sweep()
    assert visits == ["synthetic"]


@pytest.mark.asyncio
async def test_queued_manual_request_cannot_cross_an_off_on_toggle(monkeypatch):
    visits = []
    accepted = asyncio.Event()

    async def list_sessions():
        return [
            SimpleNamespace(id="old", metadata={"work_root": "synthetic-old"}, updated_at="2026-01-01"),
            SimpleNamespace(id="fresh", metadata={"work_root": "synthetic-fresh"}, updated_at="2026-01-02"),
        ]

    async def select(**kwargs):
        visits.append(kwargs["thread_id"])
        if kwargs["thread_id"] == "fresh":
            accepted.set()
        return {"status": "skipped"}

    monkeypatch.setattr(dreaming, "maybe_dream_after_turn", select)
    context = SimpleNamespace(host=SimpleNamespace(session_store=SimpleNamespace(list=list_sessions)))
    supervisor = dreaming.DreamSupervisor(context=context)
    await supervisor.start()
    try:
        supervisor.kick("synthetic-old")
        settings.set_memory_enabled(False)
        settings.set_memory_enabled(True)

        async def wait_for_consumption():
            while supervisor._wake.is_set():
                await asyncio.sleep(0)

        await asyncio.wait_for(wait_for_consumption(), timeout=2)
        supervisor.kick("synthetic-fresh")
        await asyncio.wait_for(accepted.wait(), timeout=2)
        assert visits == ["fresh"]
    finally:
        await supervisor.stop()
