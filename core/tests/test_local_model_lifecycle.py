from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import ctypes
import logging
import struct
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from lamtools_core.local_models import binding, job, runtime, tide_compact as tide, tide_service
from lamtools_core.local_models.router import create_router


PORT = 32948
BASE = f"http://127.0.0.1:{PORT}/v1"
TEST_KEY = "synthetic-bearer-never-logged"
PROVIDER = {"local_runtime": "strata", "local_ref": tide.REF}


class Worker:
    def __init__(self):
        self.code = None
        self.member_count = 1
        self.process = SimpleNamespace(pid=28741, poll=lambda: self.code)
        self.observation = job.OwnerStatus("owned", "job_member")
        self.closes = 0

    def owner_status(self, port):
        assert port == PORT
        return self.observation

    def owns(self, port):
        return self.owner_status(port).state == "owned"

    def active_processes(self):
        return self.member_count

    def close(self):
        self.closes += 1


@pytest.fixture
def running(tmp_path, monkeypatch):
    models = runtime.DesktopModels(tmp_path)
    models.enabled = True
    worker = models.job = Worker()
    models.active = {"engine": "strata", "ref": tide.REF, "model": tide.MODEL_ID, "port": PORT, "tide": True}
    endpoint = binding.LiveEndpoint("strata", tide.REF, BASE, tide.MODEL_ID, TEST_KEY,
                                    lambda: worker.owns(PORT), owner_status=lambda: worker.owner_status(PORT))
    models.endpoint = endpoint
    monkeypatch.setattr(binding, "_live", endpoint)

    async def skip_device():
        pass

    monkeypatch.setattr(models, "_refresh_device", skip_device)
    monkeypatch.setattr(runtime, "memory_snapshot", lambda: {"ramFreeMiB": 8192, "commitFreeMiB": 8192})
    return models, worker, endpoint


@asynccontextmanager
async def desktop(models):
    app = FastAPI()
    app.include_router(create_router(models, "fixture"))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        async def action(name):
            reply = await client.post("/local-models", json={"action": name},
                                      headers={"X-Sunday-Models": "fixture"})
            assert reply.status_code == 200
            return reply.json()
        yield action


@pytest.mark.parametrize("observation", [
    job.OwnerStatus("unknown", "open_listener_process_failed", 5),
    job.OwnerStatus("not_listening", "tcp_listener_absent"),
    job.OwnerStatus("foreign", "not_job_member"),
])
@pytest.mark.asyncio
async def test_status_never_kills_on_port_observation_and_recovers_same_normal_route(running, observation):
    models, worker, endpoint = running
    worker.observation = observation
    async with desktop(models) as action:
        result = await action("status")
        assert result["active"]["ref"] == tide.REF
        assert result["connectionStatus"] == observation.state and result["connectionIssue"]
        assert binding.is_published(endpoint) and worker.closes == 0
        with pytest.raises(binding.LocalModelUnavailableError):
            binding.managed_endpoint(BASE, PROVIDER, tide.MODEL_ID)
        with pytest.raises(binding.LocalModelUnavailableError):
            binding.local_key(BASE, PROVIDER, tide.MODEL_ID)
        worker.observation = job.OwnerStatus("owned", "job_member")
        result = await action("status")
        assert result["connectionStatus"] == "owned" and not result["connectionIssue"]
        assert binding.managed_endpoint(BASE, PROVIDER, tide.MODEL_ID) is endpoint
        assert binding.local_key(BASE, PROVIDER, tide.MODEL_ID) == TEST_KEY


@pytest.mark.asyncio
async def test_explicit_stop_works_even_when_owner_query_cannot_confirm(running, caplog):
    models, worker, endpoint = running
    worker.observation = job.OwnerStatus("unknown", "job_membership_query_failed", 5)
    async with desktop(models) as action:
        with caplog.at_level(logging.INFO):
            result = await action("stop")
    assert result["active"] is None and not binding.is_published(endpoint) and worker.closes == 1
    assert "event=stop pid=28741 reason=user_stop" in caplog.text
    assert TEST_KEY not in caplog.text


@pytest.mark.asyncio
async def test_supervisor_records_real_native_exit_and_releases_binding(running, caplog):
    models, worker, endpoint = running
    worker.code = 17
    with caplog.at_level(logging.INFO):
        await asyncio.wait_for(models._watch_memory(worker, check_memory=False), 2)
    assert not binding.is_published(endpoint) and worker.closes == 1 and models.active is None
    assert "event=stop pid=28741 reason=worker_exit" in caplog.text and "exit_code=17" in caplog.text
    assert "17" in models.error and TEST_KEY not in caplog.text


@pytest.mark.parametrize("count", [None, 1])
@pytest.mark.asyncio
async def test_legacy_launcher_exit_is_not_model_exit_until_its_job_is_empty(running, caplog, count):
    models, worker, endpoint = running
    worker.code, worker.member_count = 0, count
    checked = asyncio.Event()

    def observe_children():
        checked.set()
        return worker.member_count

    worker.active_processes = observe_children
    with caplog.at_level(logging.INFO):
        watch = asyncio.create_task(models._watch_memory(worker, launcher_exited=True))
        await asyncio.wait_for(checked.wait(), 2)
        assert models.active and binding.is_published(endpoint) and worker.closes == 0
        worker.member_count = 0
        await asyncio.wait_for(watch, 2)
    assert models.active is None and worker.closes == 1
    assert "event=stop pid=28741 reason=job_empty" in caplog.text and "exit_code=0" not in caplog.text


@pytest.mark.asyncio
async def test_low_memory_records_exact_existing_guard_sample(running, monkeypatch, caplog):
    models, worker, endpoint = running
    monkeypatch.setattr(runtime, "memory_snapshot", lambda: {"ramFreeMiB": 2187, "commitFreeMiB": 1421})
    with caplog.at_level(logging.INFO):
        await asyncio.wait_for(models._watch_memory(worker), 2)
    assert not binding.is_published(endpoint) and worker.closes == 1 and models.error == runtime.MEMORY_NOTICE
    assert "event=stop pid=28741 reason=low_memory" in caplog.text
    assert "ram_free_mib=2187 commit_free_mib=1421 min_ram_mib=1280 min_commit_mib=2560" in caplog.text


@pytest.mark.asyncio
async def test_startup_guard_reports_pressure_even_before_a_listener_exists(running, caplog):
    models, worker, endpoint = running
    models.active = None
    models.loading = {"engine": "strata"}

    async def start():
        runtime._check_startup_memory({"ramFreeMiB": 1105, "commitFreeMiB": 4536})

    with caplog.at_level(logging.INFO):
        models._schedule(start, "load")
        await models.worker
    assert not binding.is_published(endpoint) and worker.closes == 1
    assert "event=stop pid=28741 reason=startup_low_memory phase=load" in caplog.text
    assert "ram_free_mib=1105 commit_free_mib=4536" in caplog.text


@pytest.mark.asyncio
async def test_unmanaged_memory_guard_policy_is_not_added_to_manual_gguf(running, monkeypatch, caplog):
    models, worker, endpoint = running
    inspected = asyncio.Event()

    def poll():
        inspected.set()
        return worker.code

    def check_for_new_gate():
        pytest.fail("manual GGUF did not have this RAM guard; it must not be added")

    worker.process.poll = poll
    monkeypatch.setattr(runtime, "memory_snapshot", check_for_new_gate)
    watch = asyncio.create_task(models._watch_memory(worker, check_memory=False))
    await asyncio.wait_for(inspected.wait(), 2)
    assert binding.is_published(endpoint) and worker.closes == 0
    worker.code = 0
    await asyncio.wait_for(watch, 2)
    assert not binding.is_published(endpoint) and worker.closes == 1


@pytest.mark.asyncio
async def test_core_shutdown_has_its_own_stop_reason(running, caplog):
    models, worker, endpoint = running
    with caplog.at_level(logging.INFO):
        await models.close()
    assert not binding.is_published(endpoint) and worker.closes == 1
    assert "event=stop pid=28741 reason=core_shutdown" in caplog.text


class Fn:
    def __init__(self, fn):
        self.fn = fn

    def __call__(self, *args):
        return self.fn(*args)


@pytest.mark.parametrize("opens,query_ok,member,expected", [
    (False, False, False, ("unknown", "open_listener_process_failed", 5)),
    (True, False, False, ("unknown", "job_membership_query_failed", 5)),
    (True, True, False, ("foreign", "not_job_member", None)),
    (True, True, True, ("owned", "job_member", None)),
])
def test_windows_membership_does_not_confuse_confirmed_nonmember_and_query_failure(monkeypatch, opens, query_ok, member, expected):
    def query(_, __, out):
        out._obj.value = member
        return query_ok

    closed = []
    kernel = SimpleNamespace(OpenProcess=Fn(lambda *_: 123 if opens else 0), IsProcessInJob=Fn(query),
                             CloseHandle=Fn(closed.append))
    monkeypatch.setattr(job, "_listener_pid", lambda _: 7461)
    monkeypatch.setattr(job.ctypes, "WinDLL", lambda *_, **__: kernel, raising=False)
    monkeypatch.setattr(job.ctypes, "get_last_error", lambda: 5, raising=False)
    assert job._query_owner(456, PORT) == job.OwnerStatus(*expected)
    assert closed == ([123] if opens else [])


@pytest.mark.parametrize("mode,expected", [
    ("empty", job.OwnerStatus("not_listening", "tcp_listener_absent")),
    ("denied", job.OwnerStatus("unknown", "tcp_table_failed", 5)),
    ("growing", job.OwnerStatus("unknown", "tcp_table_growing", 122)),
    ("loopback", 8601),
    ("wildcard", job.OwnerStatus("unknown", "tcp_listener_not_loopback_bound")),
])
def test_windows_listener_table_distinguishes_absence_failure_and_success(monkeypatch, mode, expected):
    if mode in ("loopback", "wildcard"):
        ip = bytes((127, 0, 0, 1)) if mode == "loopback" else bytes(4)
        record = struct.pack("<I", 1) + struct.pack("<I4s4sIII", 2, ip, PORT.to_bytes(2, "big") + bytes(2),
                                                     0, 0, 8601)
    else:
        record = bytes(4)

    def table(buffer, size, *_):
        if mode == "denied":
            return 5
        if buffer is None or mode == "growing":
            size._obj.value = len(record)
            return 122
        ctypes.memmove(buffer, record, len(record))
        return 0

    ip_helper = SimpleNamespace(GetExtendedTcpTable=Fn(table))
    monkeypatch.setattr(job.ctypes, "WinDLL", lambda *_: ip_helper, raising=False)
    assert job._listener_pid(PORT) == expected


@pytest.mark.asyncio
async def test_private_voice_parks_idle_weights_and_next_inference_keeps_same_owner(running, monkeypatch, caplog):
    models, worker, endpoint = running
    parked = False
    client = httpx.AsyncClient

    def control(request):
        nonlocal parked
        assert request.headers["Authorization"] == f"Bearer {TEST_KEY}"
        if request.url.path == "/v1/unload":
            parked = True
            return httpx.Response(200, json={"status": "unloaded", "service": "strata", "model": tide.MODEL_ID,
                                             "loaded": False, "auto_load": True, "activity": {"in_flight": 0}})
        assert request.url.path == "/v1/chat/completions" and parked
        parked = False  # Controller auto-load semantics, using only a normal reply fixture.
        return httpx.Response(200, json={"ready": True})

    monkeypatch.setattr(tide_service.httpx, "AsyncClient",
                        lambda **kw: client(transport=httpx.MockTransport(control), **kw))
    with caplog.at_level(logging.INFO):
        assert await models.unload_tide_weights(endpoint)
    key = binding.local_key(BASE, PROVIDER, tide.MODEL_ID)
    async with client(transport=httpx.MockTransport(control)) as caller:
        reply = await caller.post(BASE + "/chat/completions", headers={"Authorization": f"Bearer {key}"})
    assert reply.json()["ready"] and not parked
    assert "event=park pid=28741 reason=private_voice" in caplog.text
    assert binding.is_published(endpoint) and worker.closes == 0 and TEST_KEY not in caplog.text
