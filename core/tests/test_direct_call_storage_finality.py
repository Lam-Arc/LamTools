"""Storage failures must not strand direct call batches or replay provider requests."""
import asyncio
from types import SimpleNamespace

import pytest

from lamtools_core.direct import DirectCallService, build_direct_operation_catalog
from lamtools_core.direct.service import ModelStore, ProviderStore
from lamtools_core.direct.store import DirectCallRecord, DirectCallStore


class FaultStore(DirectCallStore):
    def __init__(self, root, phase, persistent=False):
        super().__init__(root)
        self.phase = phase
        self.persistent = persistent
        self.failed = False

    def save(self, record):
        states = [item.status for item in record.results]
        trigger = ((self.phase == "start" and record.status == "running" and states == ["pending", "pending"])
                   or (self.phase == "first" and record.status == "running" and states == ["ok", "pending"])
                   or (self.phase == "final" and record.status == "completed"))
        if (trigger and not self.failed) or (self.failed and self.persistent):
            self.failed = True
            raise OSError("injected history write failure")
        return super().save(record)


class Executor:
    def __init__(self):
        self.prompts = []

    def build_target(self, model, **_):
        return model

    async def run_one(self, *, prompt, **_):
        self.prompts.append(prompt)
        return {"status": "ok", "text": prompt + " answer"}


@pytest.fixture
def build(tmp_path, monkeypatch):
    model = SimpleNamespace(id="test", model_id="test", enabled=True, output_type="text",
                            provider_id="local", provider="local", display_name="Test", pricing={})
    monkeypatch.setattr(ModelStore, "get_sync", lambda *a, **k: model)
    monkeypatch.setattr(ProviderStore, "resolve_model_provider", lambda *a, **k: None)

    def make(phase, persistent=False):
        store = FaultStore(tmp_path / "direct_calls", phase, persistent)
        executor = Executor()
        service = DirectCallService(data_dir=tmp_path, store=store, executor=executor)
        return build_direct_operation_catalog(service), service, store, executor
    return make


async def submit(rpc):
    result = await rpc.execute("direct.run", {"model_ref": "test", "prompts": ["one", "two"]})
    assert result.status == "ok"
    return result.payload["call"]["id"]


@pytest.mark.asyncio
@pytest.mark.parametrize("phase,status,states,prompts", [
    ("start", "failed", ["error", "error"], []),
    ("first", "failed", ["ok", "error"], ["one"]),
    ("final", "completed", ["ok", "ok"], ["one", "two"]),
])
async def test_transient_write_failure_finalizes_without_replay(build, phase, status, states, prompts):
    rpc, service, store, executor = build(phase)
    call = await submit(rpc)
    await service.wait(call)
    await asyncio.sleep(0)
    result = await rpc.execute("direct.get", {"call_id": call})
    assert result.status == "ok"
    final = result.payload["call"]
    assert store.failed and final["finished"] and final["status"] == status
    assert [item["status"] for item in final["results"]] == states
    assert executor.prompts == prompts
    assert call not in service._tasks
    if phase != "start":
        assert final["results"][0]["text"] == "one answer"
    assert store.get(call).to_dict() == final


@pytest.mark.asyncio
async def test_persistent_write_failure_reports_error_and_recovers_after_storage_returns(build):
    rpc, service, store, executor = build("final", persistent=True)
    call = await submit(rpc)
    with pytest.raises(OSError, match="injected history write failure"):
        await service.wait(call)
    await asyncio.sleep(0)
    assert call not in service._tasks
    error = await rpc.execute("direct.get", {"call_id": call})
    assert error.status == "error" and "injected history write failure" in error.payload["error"]
    assert store.get(call).status == "running"  # do not claim an uncommitted terminal state
    store.persistent = False
    final = (await rpc.execute("direct.get", {"call_id": call})).payload["call"]
    assert final["finished"] and final["status"] == "failed"
    assert [item["text"] for item in final["results"]] == ["one answer", "two answer"]
    assert [item["status"] for item in final["results"]] == ["ok", "ok"]
    assert executor.prompts == ["one", "two"]
    assert store.get(call).to_dict() == final


def test_get_does_not_recover_another_live_writer_or_legacy_record(tmp_path):
    store = DirectCallStore(tmp_path / "direct_calls")
    lease = store.claim("active", new=True)
    assert lease is not None
    try:
        store.save(DirectCallRecord(id="active", status="running"))
        store.save(DirectCallRecord(id="legacy", status="running"))
        service = DirectCallService(data_dir=tmp_path)
        assert service.get("active").status == "running"
        assert service.get("legacy").status == "running"
    finally:
        lease.release()
    assert service.get("active").status == "failed"
    assert service.get("legacy").status == "running"
