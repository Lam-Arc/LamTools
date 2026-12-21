"""Cancellation must be final for a whole direct-call batch, including its history."""
import asyncio
from types import SimpleNamespace

import pytest

from lamtools_core.direct import DirectCallService, build_direct_operation_catalog
from lamtools_core.direct.service import ModelStore, ProviderStore


class ControlledExecutor:
    def __init__(self, late_success=False):
        self.started = asyncio.Event()
        self.prompts = []
        self.late_success = late_success

    def build_target(self, model, work_root=None):
        return model

    async def run_one(self, *, prompt, on_delta, **_):
        self.prompts.append(prompt)
        if prompt == "saved":
            return {"status": "ok", "text": "first answer"}
        if prompt != "active":
            return {"status": "ok", "text": "SHOULD NOT RUN"}
        await on_delta("visible partial")
        self.started.set()
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            if not self.late_success:
                raise
            # A provider finishing cancellation late must not revive local state.
            await on_delta("late")
            return {"status": "ok", "text": "late answer"}


@pytest.fixture
def build(tmp_path, monkeypatch):
    model = SimpleNamespace(id="test", model_id="test", enabled=True, output_type="text",
                            provider_id="local", provider="local", display_name="Test", pricing={})
    monkeypatch.setattr(ModelStore, "get_sync", lambda *a, **k: model)
    monkeypatch.setattr(ProviderStore, "get_sync", lambda *a, **k: None)
    def make(late_success=False):
        executor = ControlledExecutor(late_success)
        service = DirectCallService(data_dir=tmp_path / "data", executor=executor)
        return build_direct_operation_catalog(service), service, executor
    return make


async def submit(rpc):
    start = await rpc.execute("direct.run", {"model_ref": "test", "prompts": ["saved", "active", "next"]})
    assert start.status == "ok"
    return start.payload["call"]["id"]


@pytest.mark.asyncio
@pytest.mark.parametrize("late_success", [False, True])
async def test_cancel_terminal_for_every_item_and_late_providers(build, late_success):
    rpc, service, executor = build(late_success)
    call = await submit(rpc)
    await asyncio.wait_for(executor.started.wait(), timeout=3)
    assert (await rpc.execute("direct.cancel", {"call_id": call})).status == "ok"
    at_cancel = (await rpc.execute("direct.get", {"call_id": call})).payload["call"]
    await service.wait(call)
    final = (await rpc.execute("direct.get", {"call_id": call})).payload["call"]
    assert at_cancel == final
    assert final["status"] == "cancelled" and final["finished"]
    assert [item["status"] for item in final["results"]] == ["ok", "cancelled", "cancelled"]
    assert [item["text"] for item in final["results"]] == ["first answer", "visible partial", ""]
    assert executor.prompts == ["saved", "active"]


@pytest.mark.asyncio
@pytest.mark.parametrize("late_success", [False, True])
async def test_delete_running_record_stays_deleted_after_worker_unwinds(build, late_success):
    rpc, service, executor = build(late_success)
    call = await submit(rpc)
    await asyncio.wait_for(executor.started.wait(), timeout=3)
    assert (await rpc.execute("direct.delete", {"call_id": call})).status == "ok"
    await service.wait(call)
    assert (await rpc.execute("direct.get", {"call_id": call})).status == "error"
    assert (await rpc.execute("direct.list", {})).payload["calls"] == []
    assert executor.prompts == ["saved", "active"]


@pytest.mark.asyncio
async def test_queued_batch_cancels_all_items_without_contacting_provider(build):
    rpc, service, executor = build()
    call = await submit(rpc)
    assert (await rpc.execute("direct.cancel", {"call_id": call})).status == "ok"
    await service.wait(call)
    call_data = (await rpc.execute("direct.get", {"call_id": call})).payload["call"]
    assert [item["status"] for item in call_data["results"]] == ["cancelled"] * 3
    assert not executor.prompts