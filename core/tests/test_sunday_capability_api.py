from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from lamtools_core.app.operation_catalog import OperationCatalog
from lamtools_core.app.live.context import CoreLiveOperationOutcome
from lamtools_core.app.sunday_api import SundayApiKey, create_sunday_router


@pytest.fixture
def surface(tmp_path):
    keys = SundayApiKey(tmp_path / "sunday-api.key")
    catalog = OperationCatalog()
    calls = []

    async def execute(name, *, request_id, params, context):
        calls.append((name, params))
        return CoreLiveOperationOutcome(response={"result": {"name": name, "payload": params}})

    for name in ("libraryfs.browse", "easynet.transfer.list", "easynet.proxy.mode",
                 "config.models.list", "approval.respond", "plugin.operation.approval.respond"):
        catalog.register(name, lambda _: None)
    context = SimpleNamespace(operations=catalog,
                              host=SimpleNamespace(operation_handlers=lambda: {}, execute=execute))

    async def desktop(body):
        calls.append(("desktop", body))
        return {"busy": False, "body": body}

    app = FastAPI()
    app.include_router(create_sunday_router(key=keys, context=lambda: context, desktop=desktop))
    auth = {"Authorization": "Bearer " + keys.read()}
    return TestClient(app), auth, calls, keys


def test_auth_and_dynamic_catalog(surface):
    client, auth, calls, keys = surface
    assert client.get("/api/sunday/v1/capabilities").status_code == 401
    assert client.get("/api/sunday/v1/capabilities", headers={"Authorization": "Bearer wrong"}).status_code == 401
    data = client.get("/api/sunday/v1/capabilities", headers=auth).json()
    operations = {row["name"] for row in data["operations"]}
    assert {"libraryfs.browse", "easynet.transfer.list", "easynet.proxy.mode",
            "config.models.list", "models.library_import", "stt.status",
            "tts.workshop_start", "tts.export_start"} <= operations
    assert not any("approval.respond" in name for name in operations)
    assert calls == []


def test_operations_delegate_to_same_host_and_preserve_payload(surface):
    client, auth, calls, _ = surface
    body = {"path": "E:/Documents", "showHidden": True}
    response = client.post("/api/sunday/v1/operations/libraryfs.browse", headers=auth, json=body)
    assert response.status_code == 200
    assert response.json()["payload"] == body
    assert calls == [("libraryfs.browse", body)]


def test_desktop_handles_models_and_voice_without_new_runtime(surface):
    client, auth, calls, _ = surface
    response = client.post("/api/sunday/v1/operations/models.library_import",
                           headers=auth, json={"paths": ["E:/models/model.gguf"]})
    assert response.status_code == 200
    assert calls[-1] == ("desktop", {"action": "library_import", "paths": ["E:/models/model.gguf"]})
    response = client.post("/api/sunday/v1/operations/tts.workshop_start",
                           headers=auth, json={"name": "test", "examples": []})
    assert response.status_code == 200
    assert calls[-1] == ("desktop", {"action": "read_aloud", "request": {"kind": "workshop_start", "name": "test", "examples": []}})
    assert client.post("/api/sunday/v1/operations/tts.status", headers=auth, json={"kind": "workshop_start"}).status_code == 422


def test_unknown_operations_not_executed(surface):
    client, auth, calls, _ = surface
    for name in ("unknown", "approval.respond", "plugin.operation.approval.respond"):
        assert client.post("/api/sunday/v1/operations/" + name, headers=auth, json={}).status_code == 404
    assert calls == []


def test_key_persists_rotation_revokes_previous_key(surface):
    client, auth, calls, keys = surface
    assert SundayApiKey(keys.path).read() == keys.read()
    new = keys.rotate()
    assert new != auth["Authorization"].removeprefix("Bearer ")
    assert client.get("/api/sunday/v1/capabilities", headers=auth).status_code == 401
    assert client.get("/api/sunday/v1/capabilities", headers={"Authorization": "Bearer "+new}).status_code == 200


def test_wav_export_routes_use_reader_and_one_atomic_file(tmp_path):
    import base64
    import time
    import wave

    keys = SundayApiKey(tmp_path / "key")
    catalog = OperationCatalog()
    context = SimpleNamespace(operations=catalog,
                              host=SimpleNamespace(operation_handlers=lambda: {}))
    calls = []
    block = b"\x01\x00" * 100

    async def desktop(body):
        request = body["request"]
        calls.append(request)
        if request["kind"] == "export_start":
            return {"busy": False, "total": 2}
        if request["kind"] == "next":
            return {"busy": False, "sampleRate": 24000,
                    "pcm": base64.b64encode(block).decode(),
                    "continues": False, "finished": request["seq"] == 1}
        return {"busy": False}

    # Old metadata from an earlier version must not prevent a new export.
    import json
    from lamtools_core.local_models.wav_jobs import WavJobs
    history = tmp_path / "history"
    history.mkdir()
    (history / "old.json").write_text(json.dumps({"id": "old", "status": "complete"}))
    app = FastAPI()
    app.include_router(create_sunday_router(key=keys, context=lambda: context, desktop=desktop,
                                           wav_jobs=WavJobs(desktop, history=history)))
    auth = {"Authorization": "Bearer " + keys.read()}
    with TestClient(app) as client:
        path = tmp_path / "single.wav"
        body = {"text": "a generic long-form export", "voice": "user_"+"a"*32,
                "path": str(path), "style": "auto", "rate": 1}
        response = client.post("/api/sunday/v1/operations/tts.generate_wav", headers=auth, json=body)
        assert response.status_code == 202, response.text
        job = response.json()["id"]
        for _ in range(100):
            result = client.post("/api/sunday/v1/operations/tts.export_status", headers=auth, json={"id":job}).json()
            if result["status"] not in {"queued", "running"}:
                break
            time.sleep(.01)
        assert result["status"] == "complete", result
        assert result["completedClauses"] == 2
        with wave.open(str(path), "rb") as w:
            assert (w.getframerate(), w.getsampwidth(), w.getnchannels(), w.getnframes()) == (24000, 2, 1, 200)
            assert w.readframes(200) == block * 2
        assert calls[0]["text"] == body["text"]
        assert calls[0]["voice"] == body["voice"]
        assert [r["kind"] for r in calls] == ["export_start", "next", "next", "stop"]
        assert not list(tmp_path.glob("*.partial"))
        duplicate = client.post("/api/sunday/v1/operations/tts.generate_wav", headers=auth, json=body)
        assert duplicate.status_code == 409

def test_export_paragraph_pause_is_distinct_from_live_pacing():
    from lamtools_core.local_models.reading_text import passages
    text = "A short paragraph.\n" + "An intentionally long paragraph with several clauses, each one preserving the original wording. " * 3 + "\n\nA final paragraph."
    normal = passages(text)
    exported = passages(text, paragraph_pause_ms=1000)
    assert [(x.text, x.style) for x in normal] == [(x.text, x.style) for x in exported]
    assert exported[0].pause_ms == 1000
    assert exported[-2].pause_ms == 1400
    assert exported[-1].pause_ms == normal[-1].pause_ms == 0
    assert [p.pause_ms for p in exported[1:-2]] == [p.pause_ms for p in normal[1:-2]]
    assert passages(text, paragraph_pause_ms=0)[0].pause_ms == 0

def test_skill_bundle_is_installable_and_matches_live_discovery(surface):
    import io
    import zipfile

    client, auth, _, keys = surface
    root = "/api/sunday/v1"
    advertised = client.get(root + "/capabilities", headers=auth).json()
    response = client.get(root + "/skills/bundle.zip", headers=auth)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(response.content)) as bundle:
        assert bundle.testzip() is None
        for group in advertised["groups"]:
            text = bundle.read("sunday-" + group + "/SKILL.md").decode()
            assert text.startswith("---\nname: sunday-" + group)
            assert keys.read() not in text
            assert "Invoke-Sunday" in text
            for row in advertised["operations"]:
                if row["group"] == group:
                    assert row["name"] in text
            assert text == client.get(root + "/skills/" + group, headers=auth).text


def test_pairing_ticket_is_a_native_library_operation_and_not_cached(tmp_path):
    keys = SundayApiKey(tmp_path / "key")
    context = SimpleNamespace(operations=OperationCatalog(), host=SimpleNamespace())
    calls = []

    class NativeOwner:
        async def call(self, operation, body):
            calls.append((operation, body))
            return {"ticket": "fixture-only", "expiresAt": 4294967295,
                    "persistentPairing": True, "pairingCodeRevision": 17, "port": 58348}

    app = FastAPI()
    app.include_router(create_sunday_router(key=keys, context=lambda: context, native=NativeOwner()))
    auth = {"Authorization": "Bearer " + keys.read()}
    with TestClient(app) as client:
        name = "library.transfer.pairing_ticket"
        path = "/api/sunday/v1/operations/" + name
        assert client.post(path, json={}).status_code == 401
        catalog = client.get("/api/sunday/v1/capabilities", headers=auth).json()
        row = next(row for row in catalog["operations"] if row["name"] == name)
        assert row["group"] == "library" and row["transport"] == "native"
        assert row["parameters"] == "{renew?:bool}"
        assert "fixture-only" not in str(catalog)
        skill = client.get("/api/sunday/v1/skills/library", headers=auth).text
        assert name in skill and "pairingCodeRevision" in skill and "fixture-only" not in skill
        response = client.post(path, headers=auth, json={})
        assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
        assert response.json()["ticket"] == "fixture-only"
        assert response.json()["pairingCodeRevision"] == 17
        assert client.post(path, headers=auth, json={"renew": True}).status_code == 200
        assert calls == [(name, {}), (name, {"renew": True})]


def test_pairing_ticket_requires_a_native_host(surface):
    client, auth, calls, _ = surface
    name = "library.transfer.pairing_ticket"
    assert name not in {row["name"] for row in client.get("/api/sunday/v1/capabilities", headers=auth).json()["operations"]}
    assert client.post("/api/sunday/v1/operations/" + name, headers=auth, json={}).status_code == 503
    assert calls == []


def test_native_bridge_uses_framed_loopback_and_authenticates(monkeypatch):
    import asyncio
    import json
    import struct
    from lamtools_core.app.sunday_native_bridge import NativeCapabilityBridge

    async def exercise():
        calls = []
        budgets = []
        original_timeout = asyncio.timeout
        def timeout(seconds):
            budgets.append(seconds)
            return original_timeout(seconds)
        monkeypatch.setattr(asyncio, "timeout", timeout)
        token = "a" * 64
        async def host(reader, writer):
            size, = struct.unpack("!I", await reader.readexactly(4))
            message = json.loads(await reader.readexactly(size))
            calls.append(message)
            result = ({"ticket": "fixture-only", "expiresAt": 4294967295,
                       "pairingCodeRevision": 2, "persistentPairing": True, "port": 58348}
                      if message["operation"] == "library.transfer.pairing_ticket" else {"transfers": []})
            payload = json.dumps({"result": result} if message["token"] == token
                                 else {"error": "unauthorized"}).encode()
            writer.write(struct.pack("!I", len(payload)) + payload)
            await writer.drain()
            writer.close()
            await writer.wait_closed()
        server = await asyncio.start_server(host, "127.0.0.1", 0)
        async with server:
            port = server.sockets[0].getsockname()[1]
            assert await NativeCapabilityBridge(port, token).call("library.transfer.status", {}) == {"transfers": []}
            with pytest.raises(ValueError, match="unauthorized"):
                await NativeCapabilityBridge(port, "b" * 64).call("library.transfer.status", {})
            with pytest.raises(ValueError, match="Unknown native capability"):
                await NativeCapabilityBridge(port, token).call("approval.respond", {})
            pairing = await NativeCapabilityBridge(port, token).call("library.transfer.pairing_ticket", {"renew": True})
            assert pairing["pairingCodeRevision"] == 2
            assert len(calls) == 3
            assert calls[0] == {"token": token, "operation": "library.transfer.status", "body": {}}
            assert calls[2] == {"token": token, "operation": "library.transfer.pairing_ticket", "body": {"renew": True}}
            assert budgets == [15, 15, 75]
    asyncio.run(exercise())


def test_wav_history_restarts_without_resuming_unfinished_jobs(tmp_path):
    import json
    from lamtools_core.local_models.wav_jobs import WavJobs

    async def desktop(_):
        raise AssertionError("restart must not automatically regenerate old jobs")

    for id_, state in (("completed", "complete"), ("pending", "running")):
        (tmp_path / (id_ + ".json")).write_text(json.dumps({"id": id_, "status": state}))
    jobs = WavJobs(desktop, history=tmp_path)
    assert jobs.get("completed")["status"] == "complete"
    assert jobs.get("pending")["status"] == "interrupted"
    assert jobs.get("pending")["error"] == "core_restarted"
    assert not jobs.tasks
    assert json.loads((tmp_path / "pending.json").read_text())["status"] == "interrupted"


def test_easynet_advanced_transfer_route_is_documented():
    from lamtools_core.app.sunday_capability_docs import CONTRACTS, skill_text
    contract = CONTRACTS["easynet.transfer.add"]
    assert "route?:auto/direct/proxy" in contract and "proxy?:bool" in contract
    skill = skill_text("network", [{"name": "easynet.transfer.add"}])
    assert "explicit route overrides legacy proxy boolean" in skill
    assert "Returns gid, not completion" in skill
