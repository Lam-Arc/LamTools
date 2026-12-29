import asyncio
import base64
import threading

import httpx
import pytest
from fastapi import FastAPI

from lamtools_core.local_models.router import create_router
from lamtools_core.local_models.runtime import DesktopModels


@pytest.mark.asyncio
@pytest.mark.parametrize("during", ["preparation", "render", "private_release", "private_release_timeout"])
async def test_cancelled_pull_can_retry_same_audio_without_rendering_twice(tmp_path, monkeypatch, during):
    core = DesktopModels(tmp_path)
    core.enabled = True
    voice = "user_" + "3" * 32
    session = "b" * 32
    entered, release = threading.Event(), threading.Event()
    renders = []
    releases = []
    samples = b"\x03\x05" * 1800

    def verify(_voice):
        if during == "preparation":
            entered.set()
            assert release.wait(10)
        return {"backend": "private-s2" if during.startswith("private_release") else "shared-base-v1"}

    def render(_session, clause):
        renders.append(clause.text)
        if during == "render":
            entered.set()
            assert release.wait(10)
        return samples, True

    def finish_private(_session):
        if during.startswith("private_release"):
            releases.append(_session.key)
            entered.set()
            assert release.wait(10)

    monkeypatch.setattr(core.reader.studio, "release_finished_private", finish_private)
    monkeypatch.setattr(core.reader.workshop, "voice_config", verify)
    monkeypatch.setattr(core.reader.studio, "render", render)
    app = FastAPI()
    app.include_router(create_router(core, "local"))
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 8111))
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        async def request(kind, **fields):
            response = await client.post("/local-models", headers={"X-Sunday-Models": "local"},
                                         json={"action": "read_aloud", "request": {"kind": kind, **fields}})
            assert response.status_code == 200
            return response.json()

        pending = None
        try:
            start = await request("export_start", id=session, voice=voice, style="auto",
                                  rate=1, text="Hello, this voice is ready.", offset=0)
            assert start["total"] == 1
            pending = asyncio.create_task(request("next", id=session, seq=0))
            assert await asyncio.to_thread(entered.wait, 2)
            # Ensure the actual pull is in flight, including cold preparation.
            for _ in range(100):
                if core.reader.session.cursor == -1:
                    break
                await asyncio.sleep(.01)
            assert core.reader.session.cursor == -1
            assert (await request("next", id=session, seq=0))["issue"] == "stale"
            if during == "private_release_timeout":
                assert await asyncio.wait_for(pending, 6) == {"busy": True}
            else:
                pending.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await pending
            release.set()
            result = await asyncio.wait_for(request("next", id=session, seq=0), 3)
            assert not result.get("issue"), result
            assert result["finished"]
            assert base64.b64decode(result["pcm"]).startswith(samples)
            assert len(renders) == 1
            if during.startswith("private_release"):
                assert releases == [session]
        finally:
            release.set()
            if pending is not None:
                await asyncio.gather(pending, return_exceptions=True)
            await core.close()


@pytest.mark.asyncio
async def test_private_stream_terminal_marker_can_retry_release(tmp_path, monkeypatch):
    core = DesktopModels(tmp_path)
    core.enabled = True
    session = "c" * 32
    entered, release = threading.Event(), threading.Event()
    calls = []
    monkeypatch.setattr(core.reader.workshop, "voice_config", lambda _: {"backend": "private-s2"})
    monkeypatch.setattr(core.reader.studio, "render", lambda *_: (b"\x03\x05" * 1800, True))

    def finish_private(current):
        calls.append(current.key)
        entered.set()
        assert release.wait(10)

    monkeypatch.setattr(core.reader.studio, "release_finished_private", finish_private)
    async def request(kind, **fields):
        return await core.reader.action({"kind": kind, "id": session, **fields})

    pending = None
    try:
        assert not (await request("stream_start", voice="user_" + "3" * 32, style="auto", rate=1)).get("issue")
        assert not (await request("stream_append", seq=0, text="Hello.")).get("issue")
        audio = await request("next", seq=0)
        assert audio["pcm"] and not audio["finished"] and not calls
        assert not (await request("stream_finish")).get("issue")
        pending = asyncio.create_task(request("next", seq=1))
        assert await asyncio.to_thread(entered.wait, 2)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        release.set()
        assert await request("next", seq=1) == {"busy": False, "finished": True}
        assert calls == [session]
    finally:
        release.set()
        if pending is not None:
            await asyncio.gather(pending, return_exceptions=True)
        await core.close()
