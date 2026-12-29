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

@pytest.mark.asyncio
async def test_startup_failure_supplies_redacted_diagnostics_to_desktop_status(running):
    models, worker, endpoint = running
    models.active = None
    models.loading = {"engine": "strata", "context": 131072}
    worker.code = 17
    worker.diagnostic_secrets = ("fixture-private-launch-token",)
    worker.stderr = b'FATAL: CUDA initialization failed; token=fixture-credential\nERROR: fixture-private-launch-token at C:\\Users\\PrivateUser\\model.gguf\n'
    worker.stdout = b'INFO: unrelated output\nERROR: incompatible backend'

    async def start():
        raise OSError(5, "Access denied: C:\\Users\\PrivateUser\\runtime.exe")

    models._schedule(start, "load")
    await models.worker
    async with desktop(models) as action:
        result = await action("status")
        report = result["errorDiagnostic"]
        assert "OSError" in report and "Process exit code: 17" in report
        assert "CUDA initialization failed" in report and "incompatible backend" in report
        assert "context: 131072" in report and "stderr" in report
        for private in ("PrivateUser", "fixture-credential", "fixture-private-launch-token", "unrelated output"):
            assert private not in report
        assert worker.closes == 1
        assert (await action("stop"))["errorDiagnostic"] == ""


@pytest.mark.asyncio
async def test_tide_worker_error_is_redacted_in_both_status_and_feedback(running, monkeypatch):
    models, worker, endpoint = running
    models.active = None
    models.loading = {"engine": "strata", "context": 131072, "tide": True}
    worker.code = 23
    worker.diagnostic_secrets = ("extra-private-value", "local-test-key")
    worker.stderr = (b"FATAL: CUDA initialization failed\n"
                     b"ERROR: token=demo-private-credential\n"
                     b"ERROR: extra-private-value at C:\\Users\\PrivateUser\\model.gguf\n"
                     b"ERROR: https://secret.example.invalid/project\n"
                     b"ERROR: local-report@example.invalid at 10.11.12.13\n"
                     b"ERROR: local-test-key\n")
    monkeypatch.setattr(tide_service, "memory_snapshot", lambda: {})
    monkeypatch.setattr(runtime, "low_memory", lambda _: False)

    async def start():
        await tide_service._wait_tide_ready(worker, PORT, "local-test-key", tide.MODEL_ID)

    models._schedule(start, "load")
    await models.worker
    async with desktop(models) as action:
        result = await action("status")
        assert result["retryable"] and not result["busy"]
        assert "23" in result["error"] and "CUDA initialization failed" in result["error"]
        assert "Process exit code: 23" in result["errorDiagnostic"]
        for field in ("error", "errorDiagnostic"):
            for private in ("demo-private-credential", "extra-private-value", "PrivateUser",
                            "secret.example.invalid", "local-report@example.invalid", "10.11.12.13", "local-test-key"):
                assert private not in result[field], (field, private)
        assert worker.closes == 1



@pytest.mark.asyncio
async def test_real_worker_failure_is_redacted_at_local_models_route(tmp_path, monkeypatch):
    import os
    import sys
    models = runtime.DesktopModels(tmp_path)
    models.enabled = True
    models.loading = {"engine": "strata", "tide": True}
    env = dict(os.environ, STRATA_API_KEY="fixture-short-key", FIXTURE_TOKEN="fixture-opaque-value")
    child = """import os,sys
print('ERROR: CUDA model initialization failed', file=sys.stderr, flush=True)
print('ERROR: '+os.environ['FIXTURE_TOKEN']+' at C:/Users/PrivateFixture/model.gguf',file=sys.stderr,flush=True)
print('ERROR: '+os.environ['STRATA_API_KEY'],file=sys.stderr,flush=True)
sys.exit(29)
"""
    monkeypatch.setattr(tide_service, "memory_snapshot", lambda: {})
    monkeypatch.setattr(runtime, "low_memory", lambda _: False)
    async def skip_device():
        pass
    monkeypatch.setattr(models, "_refresh_device", skip_device)
    try:
        models.job = job.ModelJob([sys.executable, "-u", "-c", child], tmp_path, env)
        worker = models.job
        async def start():
            await tide_service._wait_tide_ready(worker, PORT, "fixture-short-key", tide.MODEL_ID)
        models._schedule(start, "load")
        await asyncio.wait_for(models.worker, 10)
        async with desktop(models) as action:
            result = await action("status")
            assert not result["busy"] and result["retryable"]
            assert "29" in result["error"] and "CUDA model initialization failed" in result["error"]
            assert "Process exit code: 29" in result["errorDiagnostic"]
            for field in ("error", "errorDiagnostic"):
                assert not any(x in result[field] for x in ("fixture-short-key", "fixture-opaque-value", "PrivateFixture"))
            assert models.job is None
    finally:
        await models.close()


def test_worker_diagnostic_stderr_available_before_process_exit(tmp_path):
    import os
    import sys
    import time
    worker = job.ModelJob([sys.executable, "-u", "-c",
                           "import sys,time; print('ERROR: fixture GPU driver unavailable',file=sys.stderr,flush=True); time.sleep(20)"],
                          tmp_path, dict(os.environ))
    try:
        deadline = time.monotonic() + 4
        while b"fixture GPU driver unavailable" not in worker.stderr and time.monotonic() < deadline:
            time.sleep(.05)
        assert b"fixture GPU driver unavailable" in worker.stderr
        assert worker.process.poll() is None
    finally:
        worker.close()

@pytest.mark.asyncio
async def test_engine_reextracts_when_cached_runtime_executable_disappears(tmp_path, monkeypatch):
    import hashlib
    import zipfile
    from lamtools_core.local_models import runtime
    archive = tmp_path / "engine.zip"
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("llama-server.exe", b"fixture-executable")
    monkeypatch.setitem(runtime.ARCHIVES, "cpu", ("https://example.invalid/engine.zip", hashlib.sha256(archive.read_bytes()).hexdigest(), archive.stat().st_size))
    calls = []
    async def local_archive(*args, **kwargs):
        calls.append(1)
        return archive
    monkeypatch.setattr(runtime, "get_archive", local_archive)
    models = runtime.DesktopModels(tmp_path / "app")
    try:
        folder = await models._engine("cpu")
        (folder / "llama-server.exe").unlink()
        recovered = await models._engine("cpu")
        assert (recovered / "llama-server.exe").read_bytes() == b"fixture-executable"
        assert len(calls) == 2
    finally:
        await models.close()

def test_tide_verification_survives_transient_windows_registry_read_lock(tmp_path):
    import sys
    import json
    from threading import Timer
    from lamtools_core.local_models.file_verification import Verification
    from lamtools_core.local_models.tide_service import TIDE_VERIFICATION_REF
    if sys.platform != "win32":
        pytest.skip("Windows registry sharing behavior")
    models = runtime.DesktopModels(tmp_path)
    models.file.write_text('{"existing":{"engine":"llama"}}', encoding="utf8")
    verification = Verification({"fixture": {"digest": "a" * 64}})
    held = models.file.open("rb")
    release = Timer(.12, held.close)
    release.start()
    try:
        models._save_tide_verification(verification)
        saved = json.loads(models.file.read_text(encoding="utf8"))
        assert saved["existing"] == {"engine":"llama"}
        assert saved[TIDE_VERIFICATION_REF]["files"] == verification.records
    finally:
        release.join()
        held.close()

def test_unpack_checks_actual_extraction_volume_not_archive_volume(tmp_path, monkeypatch):
    import hashlib
    import zipfile
    from types import SimpleNamespace
    from lamtools_core.local_models import assets
    archive = tmp_path / "cached.zip"
    destination = tmp_path / "system-temp"
    destination.mkdir()
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("llama-server.exe", b"fixture" * 100)
    checks = []
    def usage(path):
        checks.append(path)
        return SimpleNamespace(free=1 if path == destination else 10**9)
    monkeypatch.setattr(assets.shutil, "disk_usage", usage)
    with pytest.raises(ValueError, match="临时"):
        assets.unpack(archive, destination, hashlib.sha256(archive.read_bytes()).hexdigest())
    assert checks == [destination] and not list(destination.iterdir())

@pytest.mark.asyncio
async def test_missing_startup_executable_reports_actual_windows_error(running, tmp_path):
    import sys
    if sys.platform != "win32":
        pytest.skip("Native Windows process launch")
    models, worker, endpoint = running
    models.active = None
    async def start():
        job.ModelJob([str(tmp_path / "missing-engine.exe")], tmp_path, {})
    models._schedule(start, "load")
    await models.worker
    async with desktop(models) as action:
        result = await action("status")
        assert "Windows" in result["error"] and "2" in result["error"] and "缺失" in result["error"]
        assert "CreateProcessW failed: 2" in result["errorDiagnostic"]
