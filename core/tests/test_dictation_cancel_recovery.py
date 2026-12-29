"""An abandoned local STT request must not race the next recognizer session."""
import asyncio
import base64
import threading

import httpx
import pytest
from fastapi import FastAPI

from lamtools_core.local_models import dictation_assets
from lamtools_core.local_models.dictation import Dictation
from lamtools_core.local_models.router import create_router
from lamtools_core.local_models.runtime import DesktopModels
from lamtools_voice import dictation_worker as worker


@pytest.mark.asyncio
@pytest.mark.parametrize("during", ["begin", "feed", "finish"])
async def test_cancelled_request_does_not_overlap_reopened_recognizer(tmp_path, monkeypatch, during):
    core = DesktopModels(tmp_path)
    core.enabled = True
    core.dictation = Dictation(tmp_path / "dictation")
    entered, release, reopened = (threading.Event() for _ in range(3))
    calls, stops = [], []
    old, new = "a" * 32, "b" * 32
    target = {"begin": worker.BEGIN, "feed": worker.AUDIO, "finish": worker.END}[during]

    def exchange(pack, packet):
        calls.append((pack, packet[:1]))
        if pack == "mixed":
            assert stops and all(stops), "old worker must be stopped before reopening"
            reopened.set()
        if pack == "zh" and packet.startswith(target):
            entered.set()
            assert release.wait(5)
        return "recognized"

    monkeypatch.setattr(dictation_assets, "ready", lambda *_, **__: True)
    monkeypatch.setattr(core.dictation, "_exchange", exchange)
    monkeypatch.setattr(core.dictation, "_stop_worker", lambda: stops.append(release.is_set()))
    app = FastAPI()
    app.include_router(create_router(core, "local"))
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 8222))
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        async def request(kind, **fields):
            response = await client.post("/local-models", headers={"X-Sunday-Models": "local"},
                                         json={"action": "dictation", "request": {"kind": kind, **fields}})
            assert response.status_code == 200
            return response.json()
        if during != "begin":
            assert (await request("begin", id=old, pack="zh"))["text"] == "recognized"
        fields = {"id": old, "pack": "zh"} if during == "begin" else {"id": old, "seq": 0}
        if during == "feed":
            fields.update(rate=16000, pcm=base64.b64encode(b"\x01\x05" * 512).decode())
        pending = asyncio.create_task(request(during, **fields))
        next_session = None
        try:
            assert await asyncio.to_thread(entered.wait, 2)
            pending.cancel()
            await asyncio.sleep(0)
            pending.cancel()
            await asyncio.sleep(0)
            next_session = asyncio.create_task(request("begin", id=new, pack="mixed"))
            assert not await asyncio.to_thread(reopened.wait, .15), "two requests used the same worker concurrently"
            assert not stops, "worker was closed with IPC still active"
        finally:
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await pending
            if next_session is not None:
                assert (await next_session)["text"] == "recognized"
            await core.close()
    assert stops and all(stops)
    assert calls[-1] == ("mixed", worker.BEGIN)
