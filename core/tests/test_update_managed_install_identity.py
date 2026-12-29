"""A queued update must never install the previously verified release."""
from __future__ import annotations

import asyncio
import hashlib
import sys
import threading
from pathlib import Path

import pytest

from lamtools_core.update import installer, managed_download, operations

pytestmark = pytest.mark.skipif(sys.platform != 'win32', reason='Windows managed update path')


class Queue:
    def __init__(self, state):
        self.state = state
        self.row = None

    async def find(self, spec):
        return None

    async def enqueue(self, spec, run):
        self.row = {
            "gid": "new-release",
            "filename": Path(spec["destination"]).name,
            "status": self.state,
            "completedLength": 0,
        }
        return self.row

    async def status(self, gid):
        return self.row


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["waiting", "active", "paused", "recoverable", "error", "removed"])
async def test_managed_update_cannot_install_previous_release(tmp_path, monkeypatch, state):
    monkeypatch.setenv("LAMTOOLS_UPDATE_DIR", str(tmp_path / "cache"))
    old = tmp_path / "Sunday_8.0.0_x64-setup.exe"
    old.write_bytes(b"previous verified test payload")
    old_digest = hashlib.sha256(old.read_bytes()).hexdigest()
    monkeypatch.setattr(installer, "_PROGRESS", {
        "state": "verified", "path": str(old), "name": old.name,
        "sha256": old_digest, "version": "8.0.0", "received": old.stat().st_size,
        "total": old.stat().st_size,
    })
    monkeypatch.setattr(installer, "_INSTALL_HANDOFF", None)
    monkeypatch.setattr(installer, "_CANCEL", threading.Event())
    monkeypatch.setattr(operations, "is_prerelease_build", lambda: False)

    launched = []
    class Process:
        def poll(self):
            return None

    monkeypatch.setattr(installer, "_launch_installer", lambda path: launched.append(path) or Process())
    payload = b"new release test payload"
    digest = hashlib.sha256(payload).hexdigest()
    offer = {
        "status": "update_available", "latest_version": "8.0.1",
        "file_name": "Sunday_8.0.1_x64-setup.exe", "sha256": digest,
        "size": len(payload), "download_url": "https://example.invalid/update.exe",
    }
    monkeypatch.setattr(operations, "check_update", lambda: offer)
    queue = Queue(state)
    catalog = operations.build_update_operation_catalog(transfers=lambda: queue)
    checked = (await catalog.execute("update.check")).payload
    started = (await catalog.execute("update.download", {"offer_id": checked["offer_id"]})).payload
    assert started["version"] == "8.0.1"
    assert started["state"] != "verified"
    denied = (await catalog.execute("update.install")).payload
    assert denied["ok"] is False
    assert launched == []

    # Once that exact file has been verified and the shared queue finishes,
    # the regular install action must work without any extra manifest lookup.
    new = installer.managed_update_path(offer["file_name"], "8.0.1", len(payload), digest)
    assert new is not None
    new.parent.mkdir(parents=True, exist_ok=True)
    new.write_bytes(payload)
    installer.restore_verified_download(new, "8.0.1", len(payload), digest)
    queue.row["status"] = "complete"
    queue.row["completedLength"] = len(payload)
    if state == "waiting":
        real_install = managed_download.run_installer
        def replace_receipt_before_install(**options):
            # Simulate a different authorized writer publishing its verified
            # receipt between the queue check and acquiring the install gate.
            installer.restore_verified_download(old, "8.0.0", old.stat().st_size, old_digest)
            return real_install(**options)
        with monkeypatch.context() as race:
            race.setattr(managed_download, "run_installer", replace_receipt_before_install)
            changed = (await catalog.execute("update.install")).payload
            assert not changed["ok"] and launched == []
        installer.restore_verified_download(new, "8.0.1", len(payload), digest)
    accepted = (await catalog.execute("update.install")).payload
    assert accepted["ok"] and accepted["quit"] and launched == [new]


@pytest.mark.asyncio
async def test_simultaneous_offers_return_the_version_actually_joined(tmp_path, monkeypatch):
    monkeypatch.setenv("LAMTOOLS_UPDATE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(installer, "_PROGRESS", {
        "state": "idle", "path": "", "name": "", "sha256": "",
        "version": "", "received": 0, "total": 0,
    })
    entered, release = asyncio.Event(), asyncio.Event()

    class WaitingQueue(Queue):
        async def enqueue(self, spec, run):
            entered.set()
            await release.wait()
            return await super().enqueue(spec, run)

    queue = WaitingQueue("waiting")

    def offer(version):
        return {
            "status": "update_available", "latest_version": version,
            "file_name": f"Sunday_{version}_x64-setup.exe",
            "sha256": hashlib.sha256(version.encode()).hexdigest(),
            "size": 20, "download_url": "https://example.invalid/update.exe",
        }

    monkeypatch.setattr(operations, "check_update", lambda: offer("8.0.1"))
    catalog = operations.build_update_operation_catalog(transfers=lambda: queue)
    first = (await catalog.execute("update.check")).payload
    monkeypatch.setattr(operations, "check_update", lambda: offer("8.0.2"))
    second = (await catalog.execute("update.check")).payload
    first_task = asyncio.create_task(catalog.execute("update.download", {"offer_id": first["offer_id"]}))
    await asyncio.wait_for(entered.wait(), 2)
    second_task = asyncio.create_task(catalog.execute("update.download", {"offer_id": second["offer_id"]}))
    await asyncio.sleep(0)
    release.set()
    first_result, second_result = await asyncio.wait_for(asyncio.gather(first_task, second_task), 2)
    assert first_result.payload["version"] == second_result.payload["version"] == "8.0.1"
    assert first_result.payload["sha256"] == second_result.payload["sha256"]
    assert first_result.payload["transfer"]["gid"] == second_result.payload["transfer"]["gid"]

@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [TimeoutError("reserve timed out"), OSError("storage unavailable"), RuntimeError("controller restarted")])
async def test_update_queue_reservation_failure_returns_retryable_error(tmp_path, monkeypatch, failure):
    monkeypatch.setenv("LAMTOOLS_UPDATE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(installer, "_PROGRESS", {"state": "idle", "path": "", "name": "", "sha256": "", "version": "", "received": 0, "total": 0})
    class FaultyQueue(Queue):
        async def enqueue(self, spec, run):
            if self.state == "broken":
                raise failure
            return await super().enqueue(spec, run)
    queue = FaultyQueue("broken")
    offer = {"status": "update_available", "latest_version": "8.9.1", "file_name": "Sunday_8.9.1_x64-setup.exe", "sha256": hashlib.sha256(b"new").hexdigest(), "size": 3, "download_url": "https://example.invalid/update.exe"}
    monkeypatch.setattr(operations, "check_update", lambda: offer)
    monkeypatch.setattr(operations, "start_download", lambda *a, **kw: pytest.fail("must not bypass the queue"))
    catalog = operations.build_update_operation_catalog(transfers=lambda: queue)
    checked = (await catalog.execute("update.check")).payload
    request = {"offer_id": checked["offer_id"]}
    failed = (await catalog.execute("update.download", request)).payload
    assert failed["ok"] is False and failed["error"]
    queue.state = "waiting"
    retried = (await catalog.execute("update.download", request)).payload
    assert retried["ok"] and retried["state"] == "downloading"
    assert retried["version"] == "8.9.1"


@pytest.mark.asyncio
async def test_lost_update_queue_row_does_not_show_previous_verified_package(tmp_path, monkeypatch):
    monkeypatch.setenv("LAMTOOLS_UPDATE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(installer, "_PROGRESS", {"state": "verified", "path": "old.exe", "name": "Sunday_8.9.0_x64-setup.exe", "sha256": hashlib.sha256(b"old").hexdigest(), "version": "8.9.0", "received": 3, "total": 3})
    monkeypatch.setattr(operations, "is_prerelease_build", lambda: False)
    queue = Queue("waiting")
    offer = {"status": "update_available", "latest_version": "8.9.1", "file_name": "Sunday_8.9.1_x64-setup.exe", "sha256": hashlib.sha256(b"new").hexdigest(), "size": 3, "download_url": "https://example.invalid/update.exe"}
    monkeypatch.setattr(operations, "check_update", lambda: offer)
    catalog = operations.build_update_operation_catalog(transfers=lambda: queue)
    checked = (await catalog.execute("update.check")).payload
    request = {"offer_id": checked["offer_id"]}
    assert (await catalog.execute("update.download", request)).payload["state"] == "downloading"
    queue.row = None
    lost = (await catalog.execute("update.status")).payload
    assert lost["state"] == "failed" and lost["version"] == "8.9.1" and lost["error"]
    assert not lost.get("path")
    assert not (await catalog.execute("update.install")).payload["ok"]
    retried = (await catalog.execute("update.download", request)).payload
    assert retried["ok"] and retried["state"] == "downloading"
