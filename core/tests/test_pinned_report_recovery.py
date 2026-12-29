"""Fault injection at the real Windows Download Center control RPC boundary."""

import asyncio
import hashlib
import json
import os
import subprocess

import pytest

from lamtools_core.local_models.pinned_transfers import PinnedTransfers, TransferRemoved


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "nt" or not os.getenv("SUNDAY_QA_NETWORK_CONTROLLER"),
                    reason="isolated Windows controller required")
@pytest.mark.parametrize("fault", ["progress", "complete", "error", "complete_ack_lost", "error_ack_lost", "unavailable", "cancel_during_report"])
async def test_pinned_worker_survives_temporary_report_failure(tmp_path, fault):
    """The real controller must not retain an orphaned active download after RPC loss."""
    body = b"verified fixture"
    target = tmp_path / "fixture.bin"
    digest = hashlib.sha256(body).hexdigest()
    child = await asyncio.create_subprocess_exec(
        os.environ["SUNDAY_QA_NETWORK_CONTROLLER"], str(tmp_path / "controller"),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
    seq, failures, writes = 0, 0, 0
    lock = asyncio.Lock()
    pending_terminal = asyncio.Event()
    async def call(method, params):
        nonlocal seq, failures
        if method == "asset.report" and params.get("event") == "complete" and fault == "cancel_during_report":
            failures += 1
            pending_terminal.set()
            raise TimeoutError("fixture control service temporarily unavailable")
        if method == "asset.report" and params.get("event") == ("error" if fault == "unavailable" else fault) and failures < 2:
            failures += 1
            raise TimeoutError("fixture temporary control pipe failure")
        async with lock:
            seq += 1
            # Match the real control transport's cancellation-safe drain.
            async def exchange():
                child.stdin.write((json.dumps({"id": seq, "method": method, "params": params}) + "\n").encode())
                await child.stdin.drain()
                return json.loads(await asyncio.wait_for(child.stdout.readline(), 5))
            transaction = asyncio.create_task(exchange())
            try:
                reply = await asyncio.shield(transaction)
            except asyncio.CancelledError:
                await asyncio.gather(transaction, return_exceptions=True)
                raise
            assert reply["id"] == seq
            if "error" in reply:
                raise ValueError(reply["error"])
            if (method == "asset.report" and fault == params.get("event", "") + "_ack_lost"
                    and failures == 0):
                failures += 1
                raise TimeoutError("fixture receipt committed but acknowledgement lost")
            return reply["result"]

    async def run(report):
        nonlocal writes
        writes += 1
        report(4)
        await asyncio.sleep(.15)
        if fault.startswith("error"):
            raise ValueError("fixture download failed")
        target.write_bytes(body)
        report(len(body))
        return target

    manager = PinnedTransfers(call, poll_seconds=.02)
    spec = {"source": "model", "kind": "fixture", "key": "pinned-fixture",
            "title": target.name, "destination": str(target), "sha256": digest,
            "expected_bytes": len(body), "max_bytes": len(body)}
    try:
        if fault == "cancel_during_report":
            waiter = asyncio.create_task(manager.transfer(spec, run))
            await asyncio.wait_for(pending_terminal.wait(), 3)
            assert await manager.cancel(spec)
            with pytest.raises(TransferRemoved):
                await asyncio.wait_for(waiter, 3)
        elif fault == "unavailable":
            # Simulate a persisted recipe which this version can no longer resolve.
            reserved = await call("asset.reserve", {
                **{k: v for k, v in spec.items() if k != "destination"},
                "directory": str(target.parent), "filename": target.name})
            manager.start()
            async def wait_error():
                while (await manager.status(reserved["gid"]))["status"] != "error":
                    await asyncio.sleep(.02)
            await asyncio.wait_for(wait_error(), 3)
        elif fault.startswith("error"):
            with pytest.raises(ValueError):
                await asyncio.wait_for(manager.transfer(spec, run), 3)
        else:
            assert await asyncio.wait_for(manager.transfer(spec, run), 3) == target
            assert target.read_bytes() == body
        rows = (await call("transfer.list", {}))["tasks"]
        assert len(rows) == 1
        expected = ("removed" if fault == "cancel_during_report" else
                    "error" if fault.startswith("error") or fault == "unavailable" else "complete")
        assert rows[0]["status"] == expected
        if fault == "cancel_during_report":
            assert failures >= 1
            assert target.read_bytes() == body
        else:
            assert failures == (1 if fault.endswith("_ack_lost") else 2)
        assert writes == (0 if fault == "unavailable" else 1)
    finally:
        await manager.close()
        if child.returncode is None:
            await call("shutdown", {})
            await asyncio.wait_for(child.communicate(), 5)

@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "nt" or not os.getenv("SUNDAY_QA_NETWORK_CONTROLLER"),
                    reason="isolated Windows controller required")
@pytest.mark.parametrize("operation", ["reserve", "claim", "report", "pause", "resume", "cancel", "retry"])
async def test_pinned_state_does_not_publish_uncommitted_mutation(tmp_path, operation):
    data = tmp_path / "controller"
    target = tmp_path / "fixture.bin"
    digest = hashlib.sha256(b"fixture").hexdigest()
    child = await asyncio.create_subprocess_exec(
        os.environ["SUNDAY_QA_NETWORK_CONTROLLER"], str(data),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
    seq = 0
    async def call(method, params):
        nonlocal seq
        seq += 1
        child.stdin.write((json.dumps({"id": seq, "method": method, "params": params}) + "\n").encode())
        await child.stdin.drain()
        reply = json.loads(await asyncio.wait_for(child.stdout.readline(), 5))
        assert reply["id"] == seq
        if "error" in reply:
            raise ValueError(reply["error"])
        return reply["result"]

    spec = {"source": "model", "kind": "fixture", "key": "pinned-fixture",
            "filename": target.name, "directory": str(target.parent), "sha256": digest,
            "expected_bytes": 7, "max_bytes": 7}
    async def rows():
        return (await call("transfer.list", {}))["tasks"]
    # A directory at the controller's own temporary state filename causes
    # deterministic write failure, without changing disk permissions.
    blocked = data / "state.next.json"
    try:
        await call("status", {})
        if operation != "reserve":
            row = await call("asset.reserve", spec)
        if operation not in {"reserve", "claim"}:
            lease = (await call("asset.claim", {}))["task"]
        if operation == "resume":
            await call("transfer.action", {"gid": row["gid"], "action": "pause"})
        elif operation == "retry":
            await call("transfer.action", {"gid": row["gid"], "action": "cancel"})
        initial = await rows()
        blocked.mkdir()
        try:
            with pytest.raises(ValueError):
                if operation == "reserve":
                    await call("asset.reserve", spec)
                elif operation == "claim":
                    await call("asset.claim", {})
                elif operation == "report":
                    await call("asset.report", {"gid": lease["gid"], "generation": lease["generation"],
                                                "event": "complete", "bytes": 7, "sha256": digest})
                else:
                    await call("transfer.action", {"gid": row["gid"], "action": operation})
            assert await rows() == initial
        finally:
            blocked.rmdir()
        if operation == "reserve":
            row = await call("asset.reserve", spec)
            assert len(await rows()) == 1
        elif operation == "claim":
            lease = (await call("asset.claim", {}))["task"]
            assert lease["gid"] == row["gid"]
            assert lease["generation"] == row["generation"] + 1
        elif operation == "report":
            receipt = await call("asset.report", {"gid": lease["gid"], "generation": lease["generation"],
                                                 "event": "complete", "bytes": 7, "sha256": digest})
            assert receipt["accepted"] is True
            assert (await rows())[0]["status"] == "complete"
        else:
            receipt = await call("transfer.action", {"gid": row["gid"], "action": operation})
            expected = {"pause": "paused", "resume": "waiting", "cancel": "removed", "retry": "waiting"}[operation]
            assert receipt["result"]["status"] == expected
            assert receipt["result"]["generation"] == initial[0]["generation"] + 1
            assert (await rows())[0]["status"] == expected
    finally:
        if child.returncode is None:
            await call("shutdown", {})
            await asyncio.wait_for(child.communicate(), 5)

@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "nt" or not os.getenv("SUNDAY_QA_NETWORK_CONTROLLER"),
                    reason="isolated Windows controller required")
async def test_pinned_worker_recovers_when_state_file_can_be_written_again(tmp_path):
    data = tmp_path / "controller"
    target = tmp_path / "fixture.bin"
    blocked = data / "state.next.json"
    body = b"verified fixture"
    digest = hashlib.sha256(body).hexdigest()
    child = await asyncio.create_subprocess_exec(
        os.environ["SUNDAY_QA_NETWORK_CONTROLLER"], str(data),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
    seq, writes = 0, 0
    lock = asyncio.Lock()
    progress_failed, complete_failed = asyncio.Event(), asyncio.Event()
    async def call(method, params):
        nonlocal seq
        async with lock:
            seq += 1
            async def exchange():
                child.stdin.write((json.dumps({"id": seq, "method": method, "params": params}) + "\n").encode())
                await child.stdin.drain()
                return json.loads(await asyncio.wait_for(child.stdout.readline(), 5))
            transaction = asyncio.create_task(exchange())
            try:
                reply = await asyncio.shield(transaction)
            except asyncio.CancelledError:
                await asyncio.gather(transaction, return_exceptions=True)
                raise
            assert reply["id"] == seq
            if "error" in reply:
                if method == "asset.report" and reply["error"].startswith("pinned_storage_unavailable:"):
                    if params["event"] == "progress":
                        progress_failed.set()
                    elif params["event"] == "complete":
                        complete_failed.set()
                raise ValueError(reply["error"])
            return reply["result"]

    async def run(report):
        nonlocal writes
        writes += 1
        blocked.mkdir()
        report(4)
        await asyncio.wait_for(progress_failed.wait(), 3)
        target.write_bytes(body)
        report(len(body))
        return target

    manager = PinnedTransfers(call, poll_seconds=.02)
    spec = {"source": "model", "kind": "fixture", "key": "pinned-fixture",
            "destination": str(target), "sha256": digest,
            "expected_bytes": len(body), "max_bytes": len(body)}
    waiter = None
    try:
        waiter = asyncio.create_task(manager.transfer(spec, run))
        await asyncio.wait_for(complete_failed.wait(), 5)
        assert not waiter.done() and target.read_bytes() == body
        rows = (await call("transfer.list", {}))["tasks"]
        assert len(rows) == 1 and rows[0]["status"] == "active"
        durable = json.loads((data / "state.json").read_text(encoding="utf-8"))
        assert durable["downloads"][0]["status"] == "active"
        blocked.rmdir()
        assert await asyncio.wait_for(waiter, 4) == target
        assert writes == 1
        durable = json.loads((data / "state.json").read_text(encoding="utf-8"))
        assert durable["downloads"][0]["status"] == "complete"
        assert (await call("transfer.list", {}))["tasks"][0]["status"] == "complete"
    finally:
        if blocked.is_dir():
            blocked.rmdir()
        if waiter is not None and not waiter.done():
            waiter.cancel()
            await asyncio.gather(waiter, return_exceptions=True)
        await manager.close()
        if child.returncode is None:
            await call("shutdown", {})
            await asyncio.wait_for(child.communicate(), 5)

@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "nt" or not os.getenv("SUNDAY_QA_NETWORK_CONTROLLER"),
                    reason="isolated Windows controller required")
async def test_claim_response_loss_and_controller_reopen_preserve_recoverable_task(tmp_path):
    data = tmp_path / "controller"
    digest = hashlib.sha256(b"fixture").hexdigest()
    async def spawn():
        return await asyncio.create_subprocess_exec(
            os.environ["SUNDAY_QA_NETWORK_CONTROLLER"], str(data),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
    child = await spawn()
    seq = 0
    async def call(method, params):
        nonlocal seq
        seq += 1
        child.stdin.write((json.dumps({"id": seq, "method": method, "params": params}) + "\n").encode())
        await child.stdin.drain()
        reply = json.loads(await asyncio.wait_for(child.stdout.readline(), 5))
        assert reply["id"] == seq
        if "error" in reply:
            raise ValueError(reply["error"])
        return reply["result"]
    try:
        reserved = await call("asset.reserve", {
            "source": "model", "kind": "fixture", "key": "pinned-fixture",
            "filename": "fixture.bin", "directory": str(tmp_path), "sha256": digest,
            "expected_bytes": 7, "max_bytes": 7})
        old = (await call("asset.claim", {}))["task"]
        # The controller did commit its claim. Simulate the parent losing the
        # acknowledgement and closing the control pipe, as NetworkRuntime does.
        child.stdin.close()
        await asyncio.wait_for(child.communicate(), 5)
        assert child.returncode == 0
        child = await spawn()
        tasks = (await call("transfer.list", {}))["tasks"]
        assert len(tasks) == 1 and tasks[0]["gid"] == reserved["gid"]
        assert tasks[0]["status"] == "recoverable"
        assert (await call("asset.claim", {}))["task"] is None
        await call("transfer.action", {"gid": reserved["gid"], "action": "resume"})
        lease = (await call("asset.claim", {}))["task"]
        assert lease["gid"] == reserved["gid"] and lease["generation"] > old["generation"]
        late = await call("asset.report", {"gid": old["gid"], "generation": old["generation"],
                                          "event": "complete", "bytes": 7, "sha256": digest})
        assert late["accepted"] is False
        assert (await call("transfer.list", {}))["tasks"][0]["status"] == "active"
    finally:
        if child.returncode is None:
            await call("shutdown", {})
            await asyncio.wait_for(child.communicate(), 5)

@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "nt" or not os.getenv("SUNDAY_QA_NETWORK_CONTROLLER"),
                    reason="isolated Windows controller required")
@pytest.mark.parametrize("fault", ["resolver_runtime", "resolver_key", "start_sync"])
async def test_pinned_start_failure_releases_lease_and_allows_retry(tmp_path, fault):
    body = b"fixture"
    target = tmp_path / "fixture.bin"
    digest = hashlib.sha256(body).hexdigest()
    child = await asyncio.create_subprocess_exec(
        os.environ["SUNDAY_QA_NETWORK_CONTROLLER"], str(tmp_path / "controller"),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
    seq, attempts, writes = 0, 0, 0
    lock = asyncio.Lock()
    fault_active = True
    reports = []

    async def call(method, params):
        nonlocal seq
        if method == "asset.report":
            reports.append(dict(params))
        async with lock:
            seq += 1
            async def exchange():
                child.stdin.write((json.dumps({"id": seq, "method": method, "params": params}) + "\n").encode())
                await child.stdin.drain()
                return json.loads(await asyncio.wait_for(child.stdout.readline(), 5))
            transaction = asyncio.create_task(exchange())
            try:
                reply = await asyncio.shield(transaction)
            except asyncio.CancelledError:
                await asyncio.gather(transaction, return_exceptions=True)
                raise
            assert reply["id"] == seq
            if "error" in reply:
                raise ValueError(reply["error"])
            return reply["result"]

    async def good_run(report):
        nonlocal writes
        writes += 1
        target.write_bytes(body)
        report(len(body))
        return target

    def bad_start(report):
        raise RuntimeError("fixture cannot initialize writer")

    def resolve(row):
        nonlocal attempts
        attempts += 1
        if fault_active:
            if fault == "resolver_runtime":
                raise RuntimeError("fixture resolver unavailable")
            if fault == "resolver_key":
                raise KeyError("fixture missing recipe")
            return bad_start
        return good_run

    manager = PinnedTransfers(call, resolve=resolve, poll_seconds=.02)
    try:
        reserved = await call("asset.reserve", {
            "source": "model", "kind": "fixture", "key": "pinned-fixture",
            "filename": target.name, "directory": str(target.parent), "sha256": digest,
            "expected_bytes": len(body), "max_bytes": len(body)})
        manager.start()

        async def wait_state(state):
            for _ in range(100):
                row = await manager.status(reserved["gid"])
                if row["status"] == state:
                    return row
                await asyncio.sleep(.02)
            pytest.fail(f"expected {state}, got {row['status']} (attempts={attempts})")

        failed = await wait_state("error")
        assert failed["canRetry"] and attempts == 1 and writes == 0
        assert not target.exists()
        assert [r["code"] for r in reports if r["event"] == "error"] == ["internal"]
        # The same row may be retried after its recipe or environment is fixed.
        fault_active = False
        await call("transfer.action", {"gid": reserved["gid"], "action": "retry"})
        complete = await wait_state("complete")
        assert complete["generation"] > failed["generation"]
        assert target.read_bytes() == body and writes == 1 and attempts == 2
        assert len((await call("transfer.list", {}))["tasks"]) == 1
    finally:
        await manager.close()
        if child.returncode is None:
            await call("shutdown", {})
            await asyncio.wait_for(child.communicate(), 5)
