import asyncio
from types import SimpleNamespace

import httpx
import pytest

from lamtools_core.local_models import runtime, tide_service as service


class StartupWorker:
    stdout = b""
    stderr = b""
    readers = ()

    def __init__(self):
        self.code = None
        self.listener = False
        self.process = SimpleNamespace(poll=lambda: self.code)

    def owns(self, port):
        return self.listener and port == 31877


def safe_memory(monkeypatch):
    monkeypatch.setattr(service, "memory_snapshot", lambda: {})
    monkeypatch.setattr(runtime, "low_memory", lambda _: False)


def test_alive_tide_can_cross_both_old_deadlines_without_false_ready(monkeypatch):
    safe_memory(monkeypatch)
    worker = StartupWorker()
    elapsed = 0.0
    calls = []

    async def tick(seconds):
        nonlocal elapsed
        elapsed += seconds
        if elapsed > 910:
            worker.listener = True

    async def discover(port, key):
        assert elapsed > 910 and port == 31877 and key == "local-test"
        calls.append(elapsed)
        if len(calls) == 1:
            raise httpx.ReadTimeout("still initializing")
        if len(calls) == 2:
            return ["other-model"]
        return ["expected-model"]

    monkeypatch.setattr(service, "asyncio", SimpleNamespace(sleep=tick))
    monkeypatch.setattr(runtime, "discover", discover)
    asyncio.run(service._wait_tide_ready(worker, 31877, "local-test", "expected-model"))
    assert len(calls) == 3
    assert calls[-1] > 910


def test_worker_exit_surfaces_real_code_and_private_diagnostic(monkeypatch):
    safe_memory(monkeypatch)
    worker = StartupWorker()
    worker.code = 23
    worker.stderr = b"native model loader failed while mapping weights; local-test"
    async def not_discovered(*args):
        pytest.fail("a dead worker cannot publish a model")
    monkeypatch.setattr(runtime, "discover", not_discovered)
    with pytest.raises(ValueError) as captured:
        asyncio.run(service._wait_tide_ready(worker, 31877, "local-test", "expected-model"))
    error = str(captured.value)
    assert "23" in error and "native model loader failed while mapping weights" in error
    assert "local-test" not in error


def test_owned_process_must_still_be_alive_when_its_probe_returns(monkeypatch):
    safe_memory(monkeypatch)
    worker = StartupWorker()
    worker.listener = True
    worker.stdout = b"worker exited after answering the model probe"
    async def discover(port, key):
        worker.code = 4
        return ["expected-model"]

    async def tick(seconds):
        pass
    monkeypatch.setattr(service, "asyncio", SimpleNamespace(sleep=tick))
    monkeypatch.setattr(runtime, "discover", discover)
    with pytest.raises(ValueError, match="worker exited after"):
        asyncio.run(service._wait_tide_ready(worker, 31877, "local-test", "expected-model"))


def test_existing_user_stop_cancels_the_real_startup_wait(monkeypatch):
    safe_memory(monkeypatch)
    worker = StartupWorker()
    async def scenario():
        waiting = asyncio.Event()
        never = asyncio.Event()
        stops = []
        async def tick(seconds):
            waiting.set()
            await never.wait()
        async def stop_job(reason):
            assert reason == "user_stop"
            stops.append(True)
            worker.code = 0
        monkeypatch.setattr(service, "asyncio", SimpleNamespace(sleep=tick))
        task = asyncio.create_task(service._wait_tide_ready(worker, 31877, "local-test", "expected-model"))
        detached = []
        async def cancel_waiter(waiter):
            assert waiter is task and not waiter.done()
            detached.append(waiter)
        core = SimpleNamespace(worker=task, _stop_job=stop_job, checker=None,
                               pinned_transfer_manager=SimpleNamespace(cancel_waiter=cancel_waiter),
                               _record_transfer=lambda _: None)
        await asyncio.wait_for(waiting.wait(), 1)
        await asyncio.wait_for(runtime.DesktopModels._stop(core), 1)
        assert task.cancelled() and stops == [True] and core.phase == "" and detached == [task]
    asyncio.run(scenario())


def test_cuda_initialization_failure_has_actionable_message(monkeypatch):
    safe_memory(monkeypatch)
    worker = StartupWorker()
    worker.code = 1
    worker.stderr = b"Sunday Tide: CUDA device unavailable (no CUDA-capable device)"
    with pytest.raises(ValueError) as captured:
        asyncio.run(service._wait_tide_ready(worker, 31877, "local-test", "expected-model"))
    message = str(captured.value)
    assert "tide.exe" in message and "CUDA device unavailable" in message
    assert "Windows" in message and "NVIDIA CUDA" in message


def test_non_error_stderr_does_not_hide_actionable_stdout(monkeypatch):
    safe_memory(monkeypatch)
    worker = StartupWorker()
    worker.code = 19
    worker.stderr = b"INFO: private startup note"
    worker.stdout = b"ERROR: unsupported model architecture"
    with pytest.raises(ValueError) as captured:
        asyncio.run(service._wait_tide_ready(worker, 31877, "local-test", "expected-model"))
    assert "unsupported model architecture" in str(captured.value)
    assert "private startup note" not in str(captured.value)


def test_diagnostic_byte_boundary_discards_partial_record():
    from lamtools_core.local_models.diagnostics import redacted_error_lines
    complete = b"ERROR: model format invalid"
    first = b"INFO: " + b"x" * 80 + b"private-partial-error"
    records = first + b"\n" + complete
    assert redacted_error_lines(records, limit=len(complete)+12) == [complete.decode()]
    assert redacted_error_lines(first, limit=12) == []
    # A worker already clipped its ring buffer before handing it to diagnostics.
    assert redacted_error_lines(records, limit=len(records)) == [complete.decode()]
