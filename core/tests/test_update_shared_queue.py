"""Windows update RPC, real Download Center/controller and real loopback Range."""
from __future__ import annotations

import asyncio
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import subprocess
import threading

import pytest

from lamtools_core.local_models.pinned_transfers import PinnedTransfers
from lamtools_core.update import installer, managed_download, operations


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "nt" or not os.getenv("SUNDAY_QA_NETWORK_CONTROLLER"),
                    reason="isolated Windows controller required")
async def test_update_uses_real_queue_and_preserves_installer_authority(tmp_path, monkeypatch):
    artifact = bytes(range(251)) * 18000
    digest = hashlib.sha256(artifact).hexdigest()
    version, name = "8.7.6", "Sunday_8.7.6_x64-setup.exe"
    first_write, release_first = threading.Event(), threading.Event()
    headers = []
    visits = []
    manifest = {"digest": digest}
    monkeypatch.setenv("LAMTOOLS_UPDATE_DIR", str(tmp_path / "update-cache"))
    idle = {**installer.progress_snapshot(), "state": "idle", "sha256": "", "version": "", "name": "", "path": ""}
    monkeypatch.setattr(installer, "_PROGRESS", dict(idle))
    monkeypatch.setattr(installer, "_CANCEL", threading.Event())
    monkeypatch.setattr(installer, "_INSTALL_HANDOFF", None)
    monkeypatch.setattr(operations, "is_prerelease_build", lambda: False)
    launched = []

    class FakeSetup:
        def poll(self):
            return None

    def launch(path):
        launched.append(path)
        return FakeSetup()
    monkeypatch.setattr(installer, "_launch_installer", launch)

    class Origin(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            header = self.headers.get("Range")
            headers.append(header)
            offset = int(header[6:-1]) if header else 0
            self.send_response(206 if offset else 200)
            if offset:
                self.send_header("Content-Range", f"bytes {offset}-{len(artifact)-1}/{len(artifact)}")
            self.send_header("Content-Length", str(len(artifact)-offset))
            self.end_headers()
            try:
                if not header and not first_write.is_set():
                    self.wfile.write(artifact[:1024*1024])
                    self.wfile.flush()
                    first_write.set()
                    if release_first.wait(10):
                        self.wfile.write(artifact[1024*1024:])
                else:
                    self.wfile.write(artifact[offset:])
            except OSError:
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Origin)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def offer():
        visits.append(True)
        return {"status": "update_available", "sha256": manifest["digest"], "size": len(artifact), "file_name": name,
                "latest_version": version, "download_url": f"http://127.0.0.1:{server.server_port}/{name}"}

    monkeypatch.setattr(operations, "check_update", offer)
    monkeypatch.setattr(managed_download, "check_update", offer)
    child, manager, sequence = None, None, 0
    lock = asyncio.Lock()

    async def call(method, params):
        nonlocal sequence
        async with lock:
            sequence += 1
            child.stdin.write((json.dumps({"id": sequence, "method": method, "params": params})+"\n").encode())
            await child.stdin.drain()
            reply = json.loads(await asyncio.wait_for(child.stdout.readline(), 10))
            assert reply["id"] == sequence
            if "error" in reply:
                raise ValueError(reply["error"])
            return reply["result"]

    async def start():
        nonlocal child, manager
        child = await asyncio.create_subprocess_exec(os.environ["SUNDAY_QA_NETWORK_CONTROLLER"], str(tmp_path/"queue"),
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                    creationflags=subprocess.CREATE_NO_WINDOW)
        manager = PinnedTransfers(call, resolve=managed_download.resolve_persisted_update, poll_seconds=.045)
        manager.start()
        return operations.build_update_operation_catalog(transfers=lambda: manager)

    async def stop():
        if manager:
            await manager.close()
        if child and child.returncode is None:
            await call("shutdown", {})
            await asyncio.wait_for(child.communicate(), 10)

    async def wait_for(fn):
        for _ in range(240):
            result = await fn()
            if result:
                return result
            await asyncio.sleep(.035)
        pytest.fail("condition timed out")

    async def cancelled_writer():
        return installer._CANCEL.is_set()

    async def terminated_writer():
        return installer.progress_snapshot()["state"] == "cancelled"

    try:
        catalog = await start()
        # A requested URL from the renderer is not an offer.
        denied = await catalog.execute("update.download", {"download_url": "not-authorized"})
        assert denied.payload == {"ok": False, "reason": "offer_expired"}
        assert not (await catalog.execute("update.install")).payload["ok"] and not launched
        checked = (await catalog.execute("update.check")).payload
        first = (await catalog.execute("update.download", {"offer_id": checked["offer_id"]})).payload
        assert first["ok"] and first["state"] == "downloading"
        gid = first["transfer"]["gid"]
        assert await asyncio.to_thread(first_write.wait, 3)
        reopened = (await catalog.execute("update.download")).payload
        assert reopened["transfer"]["gid"] == gid and len(visits) == 1
        await call("transfer.action", {"gid": gid, "action": "pause"})
        assert (await catalog.execute("update.status")).payload["transfer"]["status"] == "paused"
        await wait_for(cancelled_writer)
        release_first.set()
        await wait_for(terminated_writer)
        partial = tmp_path / "update-cache" / digest / f".{name}.{len(artifact)}.part"
        prefix = partial.stat().st_size
        assert 0 < prefix < len(artifact)
        await stop()

        # Model the original Core process having restarted, including losing the
        # in-memory offer. Direct Download Center resume must recheck the pin.
        monkeypatch.setattr(installer, "_PROGRESS", dict(idle))
        catalog = await start()
        manifest["digest"] = "a" * 64
        await call("transfer.action", {"gid": gid, "action": "resume"})

        async def rejected_stale_offer():
            task = (await call("transfer.list", {}))["tasks"][0]
            return task["gid"] == gid and task["status"] == "error"

        await wait_for(rejected_stale_offer)
        assert headers == [None] and not launched and partial.stat().st_size == prefix
        manifest["digest"] = digest
        await call("transfer.action", {"gid": gid, "action": "retry"})

        async def complete():
            tasks = (await call("transfer.list", {}))["tasks"]
            assert len(tasks) == 1 and tasks[0]["gid"] == gid
            return tasks[0] if tasks[0]["status"] == "complete" else None

        row = await wait_for(complete)
        assert row["sha256"] == digest and row["fingerprint"]
        assert len(visits) == 3 and headers == [None, f"bytes={prefix}-"]
        ready = await catalog.execute("update.status")
        assert ready.payload["state"] == "verified" and ready.payload["transfer"]["gid"] == gid and not launched
        target = partial.with_name(name)
        assert target.read_bytes() == artifact and not partial.exists()
        accepted = await catalog.execute("update.install")
        assert accepted.payload["ok"] and accepted.payload["quit"] and launched == [target]
    finally:
        release_first.set()
        await stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
