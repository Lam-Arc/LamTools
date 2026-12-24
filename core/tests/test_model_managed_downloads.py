"""Download Center integration; the optional binary test uses only a loopback fixture."""
from __future__ import annotations

import asyncio
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import threading
import time

import pytest

from lamtools_core.local_models import assets
from lamtools_core.local_models.managed_assets import download_asset


@pytest.mark.asyncio
async def test_completed_task_still_needs_the_real_component_pin(tmp_path, monkeypatch):
    data = b"component contents"
    digest = hashlib.sha256(data).hexdigest()
    monkeypatch.setitem(assets.ARCHIVES, "fixture", ("https://official.invalid/fixture.zip", digest, len(data)))
    seen = []
    progress = []

    class CompletedButWrong:
        async def transfer(self, spec, body, **kwargs):
            seen.append(spec)
            assert spec["sha256"] == digest
            assert spec["source"] == "model"
            assert spec["expected_bytes"] == len(data)
            assert callable(body)
            (tmp_path / "fixture.zip").write_bytes(b"X" * len(data))
            return {"gid": "no-native-process", "status": "complete"}

    with pytest.raises(ValueError, match="校验"):
        await assets.get_archive(tmp_path, "fixture", progress.append, manager=CompletedButWrong())
    assert len(seen) == 1 and 100 not in progress



@pytest.mark.asyncio
async def test_consumer_cancellation_does_not_cancel_the_shared_transfer(tmp_path):
    started = asyncio.Event()
    seen = []

    async def call(method, params):
        seen.append(method)
        if method == "transfer.add":
            started.set()
            return {"gid": "normal-task"}
        if started.is_set():
            return {"tasks": [{"gid": "normal-task", "status": "active", "completedLength": "512"}]}
        return {"tasks": []}

    waiter = asyncio.create_task(download_asset(call, "https://official.invalid/test.zip",
                                 tmp_path / "test.zip", "f" * 64, 1024, lambda _: None))
    await started.wait()
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    assert seen.count("transfer.add") == 1 and "transfer.action" not in seen


@pytest.mark.parametrize("reboot", [False, True])
@pytest.mark.asyncio
async def test_aria2_keeps_real_partial_and_download_center_can_retry_same_task(tmp_path, monkeypatch, reboot):
    binary = os.getenv("SUNDAY_QA_NETWORK_CONTROLLER")
    distributables = os.getenv("SUNDAY_QA_ARIA2_DIR")
    if not binary or not distributables:
        pytest.skip("requires locally rebuilt controller and pinned bundled aria2")
    data = bytes(range(256)) * (8 * 1024 * 1024 // 256)
    digest = hashlib.sha256(data).hexdigest()
    state = {"fault": True, "head": [], "sent": 0}

    class Server(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path != "/component.zip":
                self.send_error(404)
                return
            length = len(data)
            range_header = self.headers.get("Range", "")
            state["head"].append((state["fault"], range_header))
            start, limit = 0, length
            if range_header.startswith("bytes="):
                first, end = range_header[6:].split("-", 1)
                start = int(first)
                limit = min(length, int(end) + 1) if end else length
            self.send_response(206 if range_header else 200)
            if range_header:
                self.send_header("Content-Range", f"bytes {start}-{limit - 1}/{length}")
            self.send_header("Content-Length", str(limit - start))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("ETag", '"local-pinned-fixture"')
            self.end_headers()
            try:
                if state["fault"]:
                    self.wfile.write(data[start:min(start + 3 * 1024 * 1024, limit)])
                    self.wfile.flush()
                    self.connection.shutdown(socket.SHUT_WR)
                    self.close_connection = True
                else:
                    for i in range(start, limit, 128 * 1024):
                        buf = data[i:min(i + 128 * 1024, limit)]
                        self.wfile.write(buf)
                        self.wfile.flush()
                        state["sent"] += len(buf)
                        time.sleep(.025)
            except (ConnectionError, OSError):
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/component.zip"
    config, store = tmp_path / "new-controller", tmp_path / "packages"
    store.mkdir()
    engine = config / "engines"
    engine.mkdir(parents=True)
    for name in ("aria2c.exe", "aria2c.receipt.json"):
        shutil.copy2(Path(distributables) / name, engine / name)
    child = None
    seq = 0
    lock = asyncio.Lock()

    async def spawn():
        return await asyncio.create_subprocess_exec(str(binary), str(config), stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)

    async def call(method, args):
        nonlocal seq
        if method == "transfer.add":
            args = dict(args, route="direct", connections=1)
        async with lock:
            seq += 1
            child.stdin.write((json.dumps({"id": seq, "method": method, "params": args}) + "\n").encode())
            await child.stdin.drain()
            response = json.loads(await asyncio.wait_for(child.stdout.readline(), 20))
            assert response["id"] == seq
            if "error" in response:
                raise ValueError(response["error"])
            return response["result"]

    async def close():
        if child and child.returncode is None:
            await call("shutdown", {})
            await asyncio.wait_for(child.communicate(), 10)

    try:
        child = await spawn()
        settings = await call("status", {})
        await call("settings.update", {"revision": settings["revision"],
                    "settings": {"download": {"concurrency": 1, "max_tries": 1, "bytes_per_second": 0}}})
        with pytest.raises(ValueError, match="下载|重试|中断"):
            await asyncio.wait_for(download_asset(call, url, store / "component.zip", digest, len(data), lambda _: None), 30)
        row = (await call("transfer.list", {}))["tasks"][0]
        gid = row["gid"]
        assert row["source"] == "model" and row["sha256"] == digest
        assert row["status"] == "error" and row["canRetry"]
        assert (store / "component.zip.aria2").is_file(), row
        assert 0 < int(row["completedLength"]) < len(data)
        # A retry from the existing download page re-queues that same GID.
        state["fault"] = False
        if reboot:
            await close()
            child = await spawn()
            await call("transfer.recover", {})
            restored = (await call("transfer.list", {}))["tasks"][0]
            assert restored["gid"] == gid and restored["status"] == "paused"
            await call("transfer.action", {"gid": gid, "action": "resume"})
        else:
            await call("transfer.action", {"gid": gid, "action": "retry"})
        archive = await asyncio.wait_for(download_asset(call, url, store / "component.zip", digest, len(data), lambda _: None), 30)
        rows = (await call("transfer.list", {}))["tasks"]
        assert len(rows) == 1 and rows[0]["gid"] == gid and rows[0]["status"] == "complete"
        assert archive.read_bytes() == data
        assert any(not fault and start.startswith("bytes=") and not start.startswith("bytes=0-")
                   for fault, start in state["head"]), state["head"]
        assert state["sent"] < len(data), state
        print("controller reboot", reboot, "same gid; initial prefix", row["completedLength"], "bytes, resumed", state["sent"], "of", len(data))
    finally:
        try:
            await close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


def test_preallocated_aria2_file_is_not_a_cached_component(tmp_path):
    target = tmp_path / "component.zip"
    target.write_bytes(b"still not complete")
    sidecar = tmp_path / "component.zip.aria2"
    sidecar.touch()
    assert not assets.archive_present(target, target.stat().st_size)
    sidecar.unlink()
    assert assets.archive_present(target, target.stat().st_size)
