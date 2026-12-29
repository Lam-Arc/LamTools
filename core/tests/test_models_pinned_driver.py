"""Actual Windows controller/Core shared-queue acceptance using a loopback payload."""
from __future__ import annotations
import asyncio
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import subprocess
import threading

import httpx
import pytest

from lamtools_core.local_models import hf_download, hub
from lamtools_core.local_models.file_verification import Verification
from lamtools_core.local_models.pinned_transfers import PinnedTransfers
from dataclasses import replace


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "nt" or not os.getenv("SUNDAY_QA_NETWORK_CONTROLLER"), reason="isolated Windows controller required")
async def test_shared_hf_body_windows_uses_one_gid_and_real_receipt(tmp_path, monkeypatch):
    binary = os.environ["SUNDAY_QA_NETWORK_CONTROLLER"]
    data = bytes(range(251)) * 16384
    pin = hashlib.sha256(data).hexdigest()
    phase, requests = {"down": True}, []
    root = tmp_path / "模型目录"
    model = replace(next(iter(hub.MODELS.values())), filename="中文模型.gguf",
                    size=len(data), digest=pin)
    target = hub.destination(root, model)
    verification = Verification()
    child, manager, seq = None, None, 0

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path.startswith("/mirror/"):
                self.send_response(302)
                self.send_header("Location", "/data")
                self.end_headers()
                return
            prefix = self.headers.get("Range", "")
            requests.append((phase["down"], prefix))
            offset = int(prefix[6:].partition("-")[0]) if prefix else 0
            self.send_response(206 if prefix else 200)
            if prefix:
                self.send_header("Content-Range", f"bytes {offset}-{len(data) - 1}/{len(data)}")
            self.send_header("Content-Length", str(len(data)-offset))
            self.end_headers()
            try:
                if phase["down"]:
                    self.wfile.write(data[offset:1024*1024])
                    self.wfile.flush()
                    self.connection.shutdown(socket.SHUT_WR)
                else:
                    self.wfile.write(data[offset:])
            except (ConnectionError, OSError):
                pass
            self.close_connection = True

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    fixture = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(hf_download,"_base",lambda mirror:fixture+("/mirror" if mirror else "/primary"))
    monkeypatch.setattr(hf_download,"_allowed",lambda url,_: (url.scheme,url.host,url.port)==("http","127.0.0.1",server.server_port))
    monkeypatch.setattr(hf_download,"asset_client",lambda **kw:httpx.AsyncClient(trust_env=False,**kw))
    call_lock=asyncio.Lock()

    async def spawn():
        return await asyncio.create_subprocess_exec(binary,str(tmp_path/"controller"),stdin=asyncio.subprocess.PIPE,
                   stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)

    async def call(method,params):
        nonlocal seq
        async with call_lock:
            seq+=1
            # Match NetworkRuntime: a sent request drains its own response
            # even when the download pump is cancelled during shutdown.
            async def exchange():
                child.stdin.write((json.dumps({"id":seq,"method":method,"params":params},ensure_ascii=False)+"\n").encode())
                await child.stdin.drain()
                return json.loads(await asyncio.wait_for(child.stdout.readline(),10))
            transaction = asyncio.create_task(exchange())
            try:
                response = await asyncio.shield(transaction)
            except asyncio.CancelledError:
                await asyncio.gather(transaction, return_exceptions=True)
                raise
            assert response["id"]==seq
            if "error" in response:
                raise ValueError(response["error"])
            return response["result"]

    async def stop():
        if manager:
            await manager.close()
        if child and child.returncode is None:
            await call("shutdown",{})
            await asyncio.wait_for(child.communicate(),10)

    try:
        child=await spawn()
        manager=PinnedTransfers(call,poll_seconds=.04)
        rows=[]
        with pytest.raises(ValueError,match="下载中断"):
            await asyncio.wait_for(hf_download.acquire(root,model,False,lambda *_:None,
                verification=verification,manager=manager,on_task=rows.append),15)
        status=(await call("transfer.list",{}))["tasks"][0]
        gid=status["gid"]
        assert status["backend"]=="pinned_http" and status["status"]=="error"
        prefix=hf_download.partial_file(root,pin,len(data)).stat().st_size
        assert 0 < prefix < len(data) and not target.exists()
        assert rows and all(x["gid"]==gid for x in rows if x)
        await stop()

        child=await spawn()
        manager=PinnedTransfers(call,poll_seconds=.04)
        phase["down"]=False
        ready=await asyncio.wait_for(hf_download.acquire(root,model,True,lambda *_:None,
                 verification=verification,manager=manager,on_task=rows.append),15)
        assert target==ready and ready.read_bytes()==data
        tasks=(await call("transfer.list",{}))["tasks"]
        assert len(tasks)==1 and tasks[0]["gid"]==gid and tasks[0]["status"]=="complete"
        assert any(not down and header==f"bytes={prefix}-" for down,header in requests)
        assert tasks[0].get("fingerprint") and verification.checked[ready].reusable
        assert rows[-1] is None
        def no_body_read(_):
            pytest.fail("warm model should reuse its validated digest")
        monkeypatch.setattr(hf_download,"_check",no_body_read)
        prior=requests.copy()
        assert await hf_download.acquire(root,model,True,lambda *_:None,
                verification=Verification(verification.records),manager=manager)==ready
        assert requests==prior
        print("production Windows controller: equal GID, prefix",prefix,"of",len(data),"bytes, verified receipt")
    finally:
        try:
            await stop()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "nt" or not os.getenv("SUNDAY_QA_NETWORK_CONTROLLER"),
                    reason="isolated Windows controller required")
async def test_model_screen_pause_resume_and_explicit_cancel_windows(tmp_path, monkeypatch):
    """The real desktop route and hub workflow use the real Windows controller."""
    from fastapi import FastAPI
    from lamtools_core.local_models.router import create_router
    from lamtools_core.local_models.runtime import DesktopModels

    binary = os.environ["SUNDAY_QA_NETWORK_CONTROLLER"]
    data = {name: b"GGUF\x03\x00\x00\x00" + bytes([index]) * (4 * 1024 * 1024)
            for index, name in enumerate(("resume.gguf", "cancel.gguf"), 1)}
    downloads = {name: threading.Event() for name in data}
    held = {name: threading.Event() for name in data}
    requests = []
    pinned = {name: replace(hub.MODELS["q3-8"], filename=name,
                            size=len(contents), digest=hashlib.sha256(contents).hexdigest())
              for name, contents in data.items()}
    monkeypatch.setattr(hub, "MODELS", pinned)

    class Origin(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            name = self.path.rsplit("/", 1)[-1]
            body = data[name]
            header = self.headers.get("Range")
            requests.append((name, header))
            at = int(header[6:-1]) if header else 0
            self.send_response(206 if at else 200)
            if at:
                self.send_header("Content-Range", f"bytes {at}-{len(body)-1}/{len(body)}")
            self.send_header("Content-Length", str(len(body)-at))
            self.end_headers()
            try:
                if not at and not downloads[name].is_set():
                    self.wfile.write(body[:1024*1024])
                    self.wfile.flush()
                    downloads[name].set()
                    if held[name].wait(8):
                        self.wfile.write(body[1024*1024:])
                else:
                    self.wfile.write(body[at:])
            except OSError:
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Origin)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(hf_download, "_base", lambda _: origin)
    monkeypatch.setattr(hf_download, "_allowed", lambda url, _: (url.scheme,url.host,url.port)
                        == ("http", "127.0.0.1", server.server_port))
    monkeypatch.setattr(hf_download, "asset_client", lambda **opt: httpx.AsyncClient(trust_env=False, **opt))
    models = DesktopModels(tmp_path / "local-models")
    models.enabled = True
    deployments = []
    async def refresh(**_kwargs):
        models.device = {"ramFreeMiB": 48*1024, "commitFreeMiB": 72*1024}
    async def deploy(spec, plan):
        # Safe fixture sink: reaching the real post-download deployment step
        # proves the original workflow resumed; do not launch a GPU/model.
        model = spec["hf"]
        assert Path(spec["path"]).read_bytes() == data[model]
        deployments.append(model)
    monkeypatch.setattr(models, "_refresh_device", refresh)
    monkeypatch.setattr(models, "_deploy", deploy)

    seq, lock = 0, asyncio.Lock()
    child = await asyncio.create_subprocess_exec(binary, str(tmp_path/"controller"), stdin=asyncio.subprocess.PIPE,
              stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)

    async def call(method, params):
        nonlocal seq
        async with lock:
            seq += 1
            # Like NetworkRuntime._call_once, an already-sent request owns
            # its response even if the model waiter is cancelled.
            async def exchange():
                child.stdin.write((json.dumps({"id": seq, "method": method, "params": params})+"\n").encode())
                await child.stdin.drain()
                return json.loads(await asyncio.wait_for(child.stdout.readline(), 10))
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

    def screen():
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 7777)),
                                 headers={"X-Sunday-Models": "synthetic-models-token"}, base_url="http://127.0.0.1")

    async def button(client, action, **params):
        reply = await client.post("/local-models", json={"action": action, **params})
        reply.raise_for_status()
        result = reply.json()
        assert not result.get("error"), result
        return result

    async def poll(fn, predicate):
        for _ in range(120):
            result = await fn()
            if predicate(result):
                return result
            await asyncio.sleep(.05)
        pytest.fail("condition not reached")

    async def row_for(name):
        return next((row for row in (await call("transfer.list",{}))["tasks"]
                     if row["filename"] == name), {})

    async def begin(client, name):
        catalog = (await button(client, "status"))["hub"]
        offer = next(row for row in catalog if row["id"] == name)
        assert (await button(client, "hub_deploy", model=name, ticket=offer["ticket"]))["busy"]
        assert await asyncio.to_thread(downloads[name].wait, 3)
        row = await poll(lambda: row_for(name), lambda row: int(row.get("completedLength") or 0)>0)
        return row["gid"]

    manager = PinnedTransfers(call, poll_seconds=.04)
    models.pinned_transfer_manager = manager
    models.download_call = call
    app = FastAPI()
    app.include_router(create_router(models, "synthetic-models-token"))

    try:
        async with screen() as old_page:
            resume_gid = await begin(old_page, "resume.gguf")
        # Leaving the page closes its HTTP client, never the Core-owned job.
        assert (await row_for("resume.gguf"))["status"] == "active"
        async with screen() as new_page:
            await button(new_page, "pause_transfer", ref=resume_gid)
            status = await poll(lambda: button(new_page, "status"),
                                lambda state: (state.get("transfer") or {}).get("status") == "paused")
            assert status["busy"] and status["transfer"]["gid"] == resume_gid
            assert not deployments
            await button(new_page, "resume_transfer", ref=resume_gid)
            complete = await poll(lambda: row_for("resume.gguf"), lambda row: row["status"] == "complete")
            await poll(lambda: button(new_page, "status"), lambda state: not state["busy"])
            assert complete["gid"] == resume_gid and deployments == ["resume.gguf"]
            assert any(name == "resume.gguf" and header == "bytes=1048576-" for name, header in requests)

            cancel_gid = await begin(new_page, "cancel.gguf")
            stopped = await button(new_page, "stop")
            assert stopped["busy"] is False and stopped["transfer"] is None
            cancelled = await poll(lambda: row_for("cancel.gguf"), lambda row: row["status"] == "removed")
            assert cancelled["gid"] == cancel_gid
            async def writer_drained():
                return cancel_gid not in manager._running
            await poll(writer_drained, bool)
            prefix = hf_download.partial_file(models.weights, pinned["cancel.gguf"].digest,
                                             len(data["cancel.gguf"])).stat().st_size
            assert 0 < prefix < len(data["cancel.gguf"])
            assert not hub.destination(models.weights, pinned["cancel.gguf"]).exists()
            assert deployments == ["resume.gguf"]
            print("Desktop model route: left page while active; resumed same GID from 1048576 bytes;",
                  "normal workflow reached preparation; own cancel removed only the original row")
    finally:
        for release in held.values():
            release.set()
        await models.close()
        await manager.close()
        if child.returncode is None:
            await call("shutdown", {})
            await asyncio.wait_for(child.communicate(),10)
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
