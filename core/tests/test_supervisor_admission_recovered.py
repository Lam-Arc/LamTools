"""An execution owner is not usable until orphan reconciliation succeeds."""
from __future__ import annotations

import asyncio
import os
from types import SimpleNamespace

import pytest

from lamtools_core.app import rust_db
from lamtools_core import sub_agent_supervisor as module


def refs(path):
    entry = rust_db._PATH_REGISTRY.get(rust_db._canonical_path_key(path))
    return entry[1] if entry else 0


class RecoveryStore:
    def __init__(self, first):
        self.first = first
        self.entered = asyncio.Event()
        self.resume = asyncio.Event()
        self.calls = 0

    async def get(self, session_id):
        assert session_id == "orphan-session"
        self.calls += 1
        if self.calls == 1:
            self.entered.set()
            if self.first == "exception":
                raise OSError("injected state read failure")
            await self.resume.wait()
        return None


def seed(path):
    seed_owner = module.SubAgentSupervisor(parent_thread_id="parent", runner=SimpleNamespace(),
                                            database_path=path)
    try:
        if os.environ.get("SUNDAY_TEST_REQUIRE_NATIVE") == "1":
            assert seed_owner._active_rust_db() is not None
        seed_owner._save(module.SubAgentRecord(
            parent_thread_id="parent", name="worker", type="execute", model_id="fixture",
            reasoning_level="off", status="running", started_at=1,
            sub_session_id="orphan-session",
        ))
    finally:
        seed_owner.release_db()


async def admit(tmp_path, store):
    return await module.get_sub_agent_supervisor(
        parent_thread_id="parent", runner=SimpleNamespace(run=lambda: None, state_store=store),
        data_dir=tmp_path,
    )


async def cleanup(tmp_path):
    for key, owner in list(module._SUPERVISORS.items()):
        if key[0] == str(tmp_path.resolve()):
            await owner.shutdown()


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["exception", "cancel"])
async def test_failed_initial_recovery_is_not_cached_and_can_retry(tmp_path, fault):
    path = tmp_path / "sub_agents.sqlite3"
    seed(path)
    store = RecoveryStore(fault)
    task = asyncio.create_task(admit(tmp_path, store))
    try:
        await asyncio.wait_for(store.entered.wait(), 2)
        if fault == "cancel":
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            with pytest.raises(OSError, match="injected state read failure"):
                await task
        cached = module.find_sub_agent_supervisor("parent", data_dir=tmp_path)
        leaked = refs(path)
        # Retry must actually reconcile the orphan record, not merely reuse
        # an incompletely constructed runtime owner.
        owner = await admit(tmp_path, store)
        statuses = [row["status"] for row in await owner.list()]
        print("failed admission cached:", cached is not None, "lease count:", leaked,
              "retry reads:", store.calls, "statuses:", statuses)
        assert cached is None and leaked == 0
        assert store.calls == 2 and statuses == ["interrupted"]
        assert module.find_sub_agent_supervisor("parent", data_dir=tmp_path) is owner
        assert refs(path) == (1 if owner._active_rust_db() else 0)
    finally:
        store.resume.set()
        await asyncio.gather(task, return_exceptions=True)
        await cleanup(tmp_path)
    assert refs(path) == 0


@pytest.mark.asyncio
async def test_concurrent_admission_waits_for_first_recovery(tmp_path):
    path = tmp_path / "sub_agents.sqlite3"
    seed(path)
    store = RecoveryStore("gate")
    first = asyncio.create_task(admit(tmp_path, store))
    second = None
    try:
        await asyncio.wait_for(store.entered.wait(), 2)
        exposed = module.find_sub_agent_supervisor("parent", data_dir=tmp_path)
        second = asyncio.create_task(admit(tmp_path, store))
        await asyncio.sleep(0)
        premature = second.done()
        store.resume.set()
        a, b = await asyncio.wait_for(asyncio.gather(first, second), 2)
        print("owner visible while recovering:", exposed is not None,
              "concurrent call returned prematurely:", premature)
        assert exposed is None and not premature
        assert a is b and store.calls == 1
        assert (await a.list())[0]["status"] == "interrupted"
    finally:
        store.resume.set()
        await asyncio.gather(first, *([second] if second is not None else []), return_exceptions=True)
        await cleanup(tmp_path)
    assert refs(path) == 0


@pytest.mark.asyncio
async def test_cancelled_first_admission_does_not_poison_waiting_call(tmp_path):
    path = tmp_path / "sub_agents.sqlite3"
    seed(path)
    store = RecoveryStore("gate")
    first = asyncio.create_task(admit(tmp_path, store))
    second = None
    try:
        await asyncio.wait_for(store.entered.wait(), 2)
        second = asyncio.create_task(admit(tmp_path, store))
        await asyncio.sleep(0)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        owner = await asyncio.wait_for(second, 2)
        assert store.calls == 2
        assert (await owner.list())[0]["status"] == "interrupted"
        assert module.find_sub_agent_supervisor("parent", data_dir=tmp_path) is owner
    finally:
        store.resume.set()
        await asyncio.gather(first, *([second] if second is not None else []), return_exceptions=True)
        await cleanup(tmp_path)
    assert refs(path) == 0


@pytest.mark.asyncio
async def test_capacity_eviction_does_not_evict_recovering_owner(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "SUB_AGENT_MAX_SUPERVISORS", 1)
    seed(tmp_path / "sub_agents.sqlite3")
    store = RecoveryStore("gate")
    first = asyncio.create_task(admit(tmp_path, store))
    try:
        await asyncio.wait_for(store.entered.wait(), 2)
        other = await module.get_sub_agent_supervisor(
            parent_thread_id="other", runner=SimpleNamespace(run=lambda: None),
            data_dir=tmp_path,
        )
        store.resume.set()
        owner = await asyncio.wait_for(first, 2)
        assert not owner._closed
        assert (await owner.list())[0]["status"] == "interrupted"
        assert module.find_sub_agent_supervisor("parent", data_dir=tmp_path) is owner
        assert module.find_sub_agent_supervisor("other", data_dir=tmp_path) is other
        assert module.find_sub_agent_supervisor("parent") is owner
    finally:
        store.resume.set()
        await asyncio.gather(first, return_exceptions=True)
        await cleanup(tmp_path)


@pytest.mark.asyncio
async def test_close_while_recovering_does_not_republish_closed_owner(tmp_path):
    path = tmp_path / "sub_agents.sqlite3"
    seed(path)
    store = RecoveryStore("gate")
    first = asyncio.create_task(admit(tmp_path, store))
    closing = None
    try:
        await asyncio.wait_for(store.entered.wait(), 2)
        retiring = module._SUPERVISORS[(str(tmp_path.resolve()), "parent")]
        closing = asyncio.create_task(module.shutdown_parent_sub_agents("parent"))
        for _ in range(10):
            if retiring._closed:
                break
            await asyncio.sleep(0)
        assert retiring._closed
        store.resume.set()
        result = await asyncio.gather(first, closing, return_exceptions=True)
        assert isinstance(result[0], RuntimeError)
        assert result[1] is None
        assert module.find_sub_agent_supervisor("parent", data_dir=tmp_path) is None
        assert refs(path) == 0
        owner = await admit(tmp_path, store)
        assert owner is not retiring and not owner._closed
        assert (await owner.list())[0]["status"] == "interrupted"
    finally:
        store.resume.set()
        await asyncio.gather(first, *([closing] if closing is not None else []), return_exceptions=True)
        await cleanup(tmp_path)
    assert refs(path) == 0


@pytest.mark.asyncio
async def test_async_lifecycle_factory_is_built_once_during_concurrent_polls(tmp_path):
    from lamtools_core.app.operation_catalog import OperationCatalog

    catalog = OperationCatalog()
    built = []
    entered = asyncio.Event()
    resume = asyncio.Event()

    async def factory():
        built.append(SimpleNamespace(run=lambda: None))
        runner = built[-1]
        entered.set()
        await resume.wait()
        return runner

    module.register_sub_agent_lifecycle_operations(catalog, runner_factory=factory,
                                                   data_dir=tmp_path)
    polls = [asyncio.create_task(catalog.execute("sub_agent.list", {"thread_id": "parent"}))
             for _ in range(6)]
    try:
        await asyncio.wait_for(entered.wait(), 2)
        await asyncio.sleep(0)
        concurrent_builds = len(built)
        resume.set()
        results = await asyncio.wait_for(asyncio.gather(*polls), 2)
        assert all(r.status == "ok" and r.payload == {"items": []} for r in results)
        assert concurrent_builds == len(built) == 1
        owner = module.find_sub_agent_supervisor("parent", data_dir=tmp_path)
        assert owner is not None and owner.runner is built[0]
        if os.environ.get("SUNDAY_TEST_REQUIRE_NATIVE") == "1":
            assert owner._active_rust_db() is not None
    finally:
        resume.set()
        await asyncio.gather(*polls, return_exceptions=True)
        await cleanup(tmp_path)
    assert refs(tmp_path / "sub_agents.sqlite3") == 0
