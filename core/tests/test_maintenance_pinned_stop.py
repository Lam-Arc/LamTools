"""Offline regressions for explicit Stop and pinned source limits."""
import asyncio
from types import SimpleNamespace

import httpx
import pytest

from lamtools_core.local_models import hf_download, runtime
from lamtools_core.local_models.pinned_transfers import PinnedTransfers


@pytest.mark.parametrize("failure", [RuntimeError, asyncio.CancelledError])
def test_stop_cleans_worker_even_if_download_cancel_fails(failure):
    async def scenario():
        started = asyncio.Event()
        cleaned = []
        async def work():
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleaned.append("worker")
        async def fail_cancel(task):
            raise failure("offline controller")
        async def stop_job(reason):
            cleaned.append(reason)
        task = asyncio.create_task(work())
        await started.wait()
        core = SimpleNamespace(worker=task, pinned_transfer_manager=SimpleNamespace(cancel_waiter=fail_cancel),
                               _record_transfer=lambda row: cleaned.append("transfer"),
                               _stop_job=stop_job, checker=None)
        with pytest.raises(failure, match="offline controller" if failure is RuntimeError else None):
            await runtime.DesktopModels._stop(core)
        assert task.cancelled()
        assert cleaned == ["worker", "transfer", "user_stop"]
        assert core._stop_intent is None
    asyncio.run(scenario())


def test_stop_follows_waiter_to_next_download_during_lookup(tmp_path):
    async def scenario():
        manager = PinnedTransfers(None)
        a = {"destination": str(tmp_path / "a"), "source": "model", "sha256": "a"}
        b = {"destination": str(tmp_path / "b"), "source": "model", "sha256": "b"}
        first_lookup = asyncio.Event()
        second = asyncio.Event()
        cancelled = []
        async def wait():
            task = asyncio.current_task()
            manager._waiters[task] = a
            await first_lookup.wait()
            manager._waiters[task] = b
            second.set()
            await asyncio.Event().wait()
        async def cancel(spec):
            if spec is a:
                first_lookup.set()
                await second.wait()
                return False
            cancelled.append(spec)
            return True
        manager.cancel = cancel
        task = asyncio.create_task(wait())
        await asyncio.sleep(0)
        assert await manager.cancel_waiter(task)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        assert cancelled == [b]
    asyncio.run(scenario())


def test_limited_reaches_waiter_and_retry_obeys_source_cooldown(tmp_path):
    async def scenario():
        target = tmp_path / "fixture"
        spec = {"source": "model", "kind": "hf-model", "key": "fixture",
                "destination": str(target), "sha256": "a" * 64, "max_bytes": 10,
                "origin_route": "hf:revision"}
        row = {"gid": "g", "generation": 1, "status": "active",
               "directory": str(tmp_path), "filename": target.name, "sha256": spec["sha256"],
               "source": "model", "recipe": spec}
        calls = []
        async def call(method, params):
            if method == "transfer.list":
                return {"tasks": [row.copy()]}
            if method == "asset.reserve":
                return row.copy()
            if method == "asset.report":
                if params["event"] == "error":
                    row["status"] = "error"
                return {"accepted": True}
            raise AssertionError(method)
        async def run(report):
            calls.append(True)
            raise hf_download.Limited(httpx.Response(429, headers={"Retry-After": "123"}))
        manager = PinnedTransfers(call, poll_seconds=.01)
        manager.start = lambda: None
        waiter = asyncio.create_task(manager.transfer(spec, run))
        await asyncio.sleep(0)
        await manager._worker(row.copy(), run)
        with pytest.raises(hf_download.Limited) as captured:
            await asyncio.wait_for(waiter, 1)
        assert captured.value.delay == 123
        assert 120 <= manager.sources.wait(False) <= 123
        assert manager.sources.wait(True) == 0
        row.update(status="active", generation=2)
        await asyncio.wait_for(manager._worker(row.copy(), run), 1)
        assert calls == [True]
        assert row["status"] == "error"
    asyncio.run(scenario())

def test_stop_does_not_cancel_an_unrelated_waiter():
    async def scenario():
        manager = PinnedTransfers(None)
        async def unrelated():
            await asyncio.Event().wait()
        task = asyncio.create_task(unrelated())
        await asyncio.sleep(0)
        assert await manager.cancel_waiter(task) is False
        assert not task.done()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    asyncio.run(scenario())


def test_desktop_and_queue_use_same_existing_source_cooldown(tmp_path):
    async def scenario():
        desktop = object.__new__(runtime.DesktopModels)
        desktop.sources = hf_download.Sources()
        manager = PinnedTransfers(None)
        desktop.pinned_transfer_manager = manager
        assert manager.sources is desktop.sources
        desktop.sources.pause(True, 80)
        reports = []
        async def call(method, params):
            assert method == "asset.report"
            reports.append(params)
            return {"accepted": True}
        manager._call = call
        invoked = []
        async def run(report):
            invoked.append(True)
            target = tmp_path / "fixture"
            target.write_bytes(b"x")
            return target
        row = {"gid": "g", "generation": 1, "directory": str(tmp_path), "filename": "fixture",
               "source": "model", "sha256": "a" * 64,
               "recipe": {"kind": "hf-model", "key": "fixture", "origin_route": "hf-mirror:revision"}}
        await manager._worker(row, run)
        assert not invoked and reports[-1]["event"] == "error"
        row["recipe"]["origin_route"] = "hf:revision"
        await manager._worker(row, run)
        assert invoked == [True] and reports[-1]["event"] == "complete"
    asyncio.run(scenario())

def test_old_limit_does_not_replace_a_later_generation_error(tmp_path):
    async def scenario():
        spec = {"source": "model", "kind": "hf-model", "key": "fixture",
                "destination": str(tmp_path / "fixture"), "sha256": "a" * 64,
                "origin_route": "hf:revision"}
        row = {"gid": "g", "generation": 1, "status": "active",
               "directory": str(tmp_path), "filename": "fixture",
               "source": "model", "sha256": spec["sha256"], "recipe": spec}
        reading, resume = asyncio.Event(), asyncio.Event()
        async def call(method, params):
            if method == "asset.reserve":
                return row.copy()
            if method == "transfer.list":
                reading.set()
                await resume.wait()
                return {"tasks": [row.copy()]}
            if method == "asset.report":
                return {"accepted": True}
            raise AssertionError(method)
        async def limited(report):
            raise hf_download.Limited(httpx.Response(429, headers={"Retry-After": "123"}))
        manager = PinnedTransfers(call)
        manager.start = lambda: None
        waiter = asyncio.create_task(manager.transfer(spec, limited))
        await reading.wait()
        await manager._worker(row.copy(), limited)
        row.update(generation=2, status="error", errorText="later failure")
        resume.set()
        with pytest.raises(ValueError, match="later failure") as captured:
            await asyncio.wait_for(waiter, 1)
        assert not isinstance(captured.value, hf_download.Limited)
    asyncio.run(scenario())
