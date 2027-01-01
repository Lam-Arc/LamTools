"""A completed voice dependency must be repairable through explicit acquisition."""
import asyncio
import hashlib
import json
import os
import subprocess

import httpx
import pytest

from lamtools_core.local_models import voice_training_assets as assets
from lamtools_core.local_models.pinned_transfers import PinnedTransfers
from lamtools_core.local_models.speech_download import managed_speech_scope


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "nt" or not os.getenv("SUNDAY_QA_NETWORK_CONTROLLER"),
                    reason="isolated Windows controller required")
@pytest.mark.parametrize("damage", ["same_size", "truncated", "unchanged", "missing", "concurrent", "failed_repair"])
async def test_explicit_voice_dependency_reacquisition(tmp_path, monkeypatch, damage):
    body = b"verified voice dependency fixture"
    target = tmp_path / "fixture.whl"
    digest = hashlib.sha256(body).hexdigest()
    downloads = []
    fail_download = False
    def respond(request):
        downloads.append(str(request.url))
        return httpx.Response(200, content=b"x" * len(body) if fail_download else body)
    monkeypatch.setattr(assets, "asset_client", lambda **kw: httpx.AsyncClient(
        transport=httpx.MockTransport(respond), **kw))
    child = await asyncio.create_subprocess_exec(
        os.environ["SUNDAY_QA_NETWORK_CONTROLLER"], str(tmp_path / "controller"),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
    seq = 0
    lock = asyncio.Lock()
    async def call(method, params):
        nonlocal seq
        async with lock:
            seq += 1
            async def exchange():
                child.stdin.write((json.dumps({"id": seq, "method": method, "params": params}) + "\n").encode())
                await child.stdin.drain()
                return json.loads(await asyncio.wait_for(child.stdout.readline(), 5))
            task = asyncio.create_task(exchange())
            try:
                reply = await asyncio.shield(task)
            except asyncio.CancelledError:
                await asyncio.gather(task, return_exceptions=True)
                raise
            assert reply["id"] == seq
            if "error" in reply:
                raise ValueError(reply["error"])
            return reply["result"]

    manager = PinnedTransfers(call, poll_seconds=.02)
    async def acquire():
        with managed_speech_scope(manager):
            return await asyncio.wait_for(assets._download(
                "https://files.pythonhosted.org/fixture.whl", digest, len(body), target,
                lambda *_: None, lambda: False, size=len(body)), 5)
    async def rows():
        return (await call("transfer.list", {}))["tasks"]
    try:
        assert await acquire() == target
        initial, = await rows()
        assert initial["status"] == "complete" and target.read_bytes() == body
        if damage in {"same_size", "concurrent", "failed_repair"}:
            target.write_bytes(b"x" * len(body))
        elif damage == "truncated":
            target.write_bytes(b"x")
        elif damage == "missing":
            target.unlink()
        if damage == "failed_repair":
            fail_download = True
            with pytest.raises(ValueError):
                await acquire()
            failed, = await rows()
            assert failed["gid"] == initial["gid"] and failed["status"] == "error"
            assert target.read_bytes() == b"x" * len(body)
            fail_download = False
        if damage == "concurrent":
            assert await asyncio.gather(acquire(), acquire()) == [target, target]
        else:
            assert await acquire() == target
        final, = await rows()
        assert final["gid"] == initial["gid"]
        assert final["status"] == "complete"
        assert target.read_bytes() == body
        assert len(downloads) == (1 if damage == "unchanged" else 3 if damage == "failed_repair" else 2)
        if damage != "unchanged":
            assert final["generation"] > initial["generation"]
            # A stale checksum report cannot restart the newer completed row.
            stale = await call("asset.reserve", {
                "source": "speech", "kind": "workshop-dependency",
                "key": f"{target.name}:{digest}", "filename": target.name,
                "directory": str(target.parent), "sha256": digest,
                "expected_bytes": len(body), "max_bytes": len(body),
                "repair_generation": initial["generation"],
            })
            assert stale["gid"] == final["gid"] and stale["status"] == "complete"
            assert stale["generation"] == final["generation"]
    finally:
        await manager.close()
        if child.returncode is None:
            await call("shutdown", {})
            await asyncio.wait_for(child.communicate(), 5)
