"""Playback must acknowledge once and keep pulling while cold native assets verify."""
import asyncio
import base64
import threading

import httpx
import pytest
from fastapi import FastAPI

from lamtools_core.local_models.router import create_router
from lamtools_core.local_models.runtime import DesktopModels


VOICE = "user_" + "1" * 32
SESSION = "a" * 32


@pytest.mark.asyncio
async def test_cold_reading_start_acknowledges_before_diagnostic_io(tmp_path, monkeypatch):
    core = DesktopModels(tmp_path)
    core.enabled = True
    verifying, disk_ready = threading.Event(), threading.Event()
    prepared = 0

    def verify_voice(voice):
        nonlocal prepared
        assert voice == VOICE
        prepared += 1
        verifying.set()
        assert disk_ready.wait(4), "test did not allow verified output"
        return {"backend": "shared-base-v1"}

    monkeypatch.setattr(core.reader.workshop, "voice_config", verify_voice)
    samples = b"\x03\x05" * 1800
    rendered = []

    def render(session, clause):
        rendered.append(clause.text)
        return samples, True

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

        task = asyncio.create_task(request("start", id=SESSION, voice=VOICE, style="auto",
                                           rate=1, text="Hello, this voice is ready.", offset=0))
        try:
            assert await asyncio.to_thread(verifying.wait, 1.5)
            done, _ = await asyncio.wait([task], timeout=.75)
            assert done, "the native UI start is waiting on asset verification instead of acknowledging"
            assert task.result()["total"] == 1
            pull = asyncio.create_task(request("next", id=SESSION, seq=0))
            await asyncio.sleep(0)
            assert not rendered, "no audio may be generated before byte verification"
            disk_ready.set()
            result = await asyncio.wait_for(pull, 2)
            assert base64.b64decode(result["pcm"]).startswith(samples)
            assert prepared == 1 and len(rendered) == 1
        finally:
            disk_ready.set()
            await asyncio.gather(task, return_exceptions=True)
            await core.close()

@pytest.mark.asyncio
async def test_workshop_catalog_is_available_while_local_runtime_is_checked(tmp_path, monkeypatch):
    core = DesktopModels(tmp_path)
    core.enabled = True
    verifier_started, verifier_can_finish = threading.Event(), threading.Event()
    imported = [{"id": VOICE, "label": "Persisted LoRA"}]
    setup = {"state": "ready", "knownBytes": 0, "additional": False, "playbackReady": True}
    verifications = 0

    def verify_setup():
        nonlocal verifications
        verifications += 1
        verifier_started.set()
        assert verifier_can_finish.wait(4)
        return setup

    monkeypatch.setattr(core.reader.workshop, "_catalog", lambda: imported)
    monkeypatch.setattr(core.reader.workshop, "_setup_status", verify_setup)
    app = FastAPI()
    app.include_router(create_router(core, "local"))
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 8111))
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        async def request(kind):
            response = await client.post("/local-models", headers={"X-Sunday-Models": "local"},
                                         json={"action": "read_aloud", "request": {"kind": kind}})
            assert response.status_code == 200
            return response.json()

        try:
            catalog = await asyncio.wait_for(request("workshop_voices"), .65)
            assert catalog["voices"] == imported
            assert not verifier_started.is_set(), "the voice list is coupled to expensive native assets"
            checking = await asyncio.wait_for(request("workshop_status"), .65)
            assert verifier_started.is_set()
            assert checking["checking"] is True and checking["voices"] == imported
            second = await asyncio.wait_for(request("workshop_download_status"), .65)
            assert second["checking"] is True and verifications == 1
            verifier_can_finish.set()
            completed = await asyncio.wait_for(request("workshop_status"), .65)
            assert completed["setup"] == setup and completed["voices"] == imported
        finally:
            verifier_can_finish.set()
            await core.close()

@pytest.mark.asyncio
async def test_default_reading_status_distinguishes_verification_from_a_missing_pack(tmp_path, monkeypatch):
    core = DesktopModels(tmp_path)
    core.enabled = True
    checking, verified = threading.Event(), threading.Event()
    attempts = 0

    def cold_status():
        nonlocal attempts
        attempts += 1
        checking.set()
        assert verified.wait(4)
        return {"ready": True, "available": True, "bytes": 0}

    monkeypatch.setattr(core.reader.studio, "status", cold_status)
    monkeypatch.setattr(core.reader.workshop, "trained_catalog", lambda **_: {"sunday-trained-v1": {}})
    app = FastAPI()
    app.include_router(create_router(core, "local"))
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 8111))
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        async def status():
            response = await client.post("/local-models", headers={"X-Sunday-Models": "local"},
                                         json={"action": "read_aloud", "request": {"kind": "status"}})
            assert response.status_code == 200
            return response.json()

        try:
            reply = await asyncio.wait_for(status(), .65)
            assert checking.is_set() and reply["checking"] and not reply["busy"]
            assert (await asyncio.wait_for(status(), .65))["checking"]
            assert attempts == 1
            verified.set()
            final = await asyncio.wait_for(status(), .65)
            assert not final.get("checking") and final["ready"] and not final["busy"]
        finally:
            verified.set()
            await core.close()

@pytest.mark.asyncio
async def test_cold_stream_accepts_text_and_can_stop_before_audio(tmp_path, monkeypatch):
    from lamtools_core.local_models.reading import Reader

    reader = Reader(tmp_path)
    entered, can_finish = threading.Event(), threading.Event()

    def verify_voice(_voice):
        entered.set()
        assert can_finish.wait(4)
        return {"backend": "shared-base-v1"}

    def should_not_render(*_args):
        pytest.fail("cold, stopped playback rendered a late packet")

    monkeypatch.setattr(reader.workshop, "voice_config", verify_voice)
    monkeypatch.setattr(reader.studio, "render", should_not_render)
    try:
        ack = await asyncio.wait_for(reader.action({"kind": "stream_start", "id": SESSION,
                                                    "voice": VOICE, "style": "auto", "rate": 1}), .65)
        assert ack["total"] == 0 and entered.is_set()
        appended = await reader.action({"kind": "stream_append", "id": SESSION, "seq": 0,
                                        "text": "The input keeps flowing."})
        assert appended["total"] > 0
        pending = asyncio.create_task(reader.action({"kind": "next", "id": SESSION, "seq": 0}))
        await asyncio.sleep(0)
        assert not (await reader.action({"kind": "stop", "id": SESSION}))["busy"]
        can_finish.set()
        assert (await asyncio.wait_for(pending, .65))["issue"] == "stale"
    finally:
        can_finish.set()
        await reader.close()
