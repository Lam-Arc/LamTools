from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path

import httpx
import pytest


@pytest.fixture
def jobs_module():
    path = (Path(__file__).resolve().parents[1] / "src/lamtools_core/plugins/bundled/"
            "network-exploration/subscription_jobs.py")
    spec = importlib.util.spec_from_file_location("easynet_subscription_fixture", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.modules.pop(spec.name, None)


@pytest.mark.asyncio
async def test_slow_subscription_is_observable_and_does_not_touch_old_proxy(jobs_module, monkeypatch):
    entered, release = asyncio.Event(), asyncio.Event()
    commands = []

    async def fetch(source, progress):
        assert source == "https://fixture.invalid/sub"
        progress.stage = "receiving"
        progress.received_bytes = 7
        progress.total_bytes = None
        entered.set()
        await release.wait()
        return "proxies: []"

    async def call(method, params):
        commands.append(method)
        return {"running": True, "saved": True}

    async def prepare():
        commands.append("engine assets")

    monkeypatch.setattr(jobs_module, "fetch_subscription", fetch)
    jobs = jobs_module.SubscriptionJobs(call, prepare)
    created = jobs.start({"subscription": "https://fixture.invalid/sub"})["job"]
    await asyncio.wait_for(entered.wait(), 1)
    receipt = (await jobs.control({"action": "status"}))["job"]
    assert receipt["id"] == created["id"]
    assert receipt["received_bytes"] == 7 and receipt["total_bytes"] is None
    assert receipt["can_cancel"] is True
    assert commands == []
    # A second click cannot replace the current task.
    assert jobs.start({"subscription": "https://other.invalid/sub"})["job"]["id"] == created["id"]
    release.set()
    await asyncio.wait_for(jobs.task, 1)
    assert commands == ["proxy.validate_profile", "engine assets", "proxy.prepare_profile", "proxy.commit_profile"]
    assert (await jobs.control({"action": "status"}))["job"]["state"] == "succeeded"


@pytest.mark.asyncio
async def test_cancelled_subscription_never_commits_and_status_has_no_link(jobs_module, monkeypatch):
    ready = asyncio.Event()

    async def blocked_fetch(_, progress):
        progress.stage = "connecting"
        ready.set()
        await asyncio.Future()

    async def no_command(*_):
        raise AssertionError("the old route cannot be changed")

    monkeypatch.setattr(jobs_module, "fetch_subscription", blocked_fetch)
    jobs = jobs_module.SubscriptionJobs(no_command, no_command)
    started = jobs.start({"subscription": "https://fixture.invalid/?key=hidden"})["job"]
    await asyncio.wait_for(ready.wait(), 1)
    p = (await jobs.control({"action": "cancel", "id": started["id"]}))["job"]
    assert p["state"] == "cancelled"
    assert "hidden" not in repr(p)
    assert not p["can_retry"] and not p["can_cancel"]


@pytest.mark.asyncio
async def test_failed_start_retries_saved_config_without_refetching(jobs_module, monkeypatch):
    calls = []

    async def fetch(*_):
        calls.append("fetch")
        return "proxies: []"

    async def call(method, _params):
        calls.append(method)
        if method == "proxy.commit_profile":
            return {"saved": True, "running": False, "error": "内核未就绪"}
        return {}

    async def engine():
        calls.append("engine")

    monkeypatch.setattr(jobs_module, "fetch_subscription", fetch)
    jobs = jobs_module.SubscriptionJobs(call, engine)
    p = jobs.start({"subscription": "https://fixture.invalid/sub"})["job"]
    await jobs.task
    status = (await jobs.control({"action": "status"}))["job"]
    assert status["saved"] and status["can_retry"] and status["state"] == "failed"
    await jobs.control({"action": "retry", "id": p["id"]})
    await jobs.task
    assert calls.count("fetch") == 1 and calls[-1] == "proxy.start"
    assert (await jobs.control({"action": "status"}))["job"]["running"]


@pytest.mark.asyncio
async def test_download_routes_each_https_hop_and_reports_real_body_bytes(jobs_module, monkeypatch):
    policy, events = [], []
    first = "https://fixture.invalid/from"
    next_url = "https://headers.invalid/next"

    class Body(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"abc"
            assert p.received_bytes == 3
            assert p.total_bytes is None
            yield b"xyz"

    def handler(request):
        events.append(str(request.url))
        if str(request.url) == first:
            return httpx.Response(302, headers={"location": next_url})
        return httpx.Response(200, stream=Body())

    def kwargs(url):
        policy.append(url)
        return {"trust_env": False, "transport": httpx.MockTransport(handler)}

    monkeypatch.setattr(jobs_module, "httpx_client_kwargs", kwargs)
    p = jobs_module.Progress("fixture")
    assert await jobs_module.fetch_subscription(first, p) == "abcxyz"
    assert policy == events == [first, next_url]
    assert p.received_bytes == 6


@pytest.mark.asyncio
async def test_insecure_redirect_stops_before_following(jobs_module, monkeypatch):
    actions = []

    def kwargs(url):
        actions.append(url)
        return {"trust_env": False, "transport": httpx.MockTransport(lambda request:
            httpx.Response(302, headers={"location": "http://different.invalid/"}))}

    monkeypatch.setattr(jobs_module, "httpx_client_kwargs", kwargs)
    with pytest.raises(jobs_module.ImportFailure) as failure:
        await jobs_module.fetch_subscription("https://fixture.invalid/link?secret=1", jobs_module.Progress("fixture"))
    assert failure.value.code == "invalid_url"
    assert "secret" not in str(failure.value)
    assert len(actions) == 1


@pytest.mark.asyncio
async def test_cancelling_inflight_validation_does_not_cancel_the_shared_pipe(jobs_module):
    entered, release = asyncio.Event(), asyncio.Event()
    trace = []

    async def call(method, _params):
        trace.append(method)
        entered.set()
        await release.wait()
        trace.append("pipe-ack")
        return {}

    async def never_prepare():
        raise AssertionError("cancel cannot reach configuration staging")

    jobs = jobs_module.SubscriptionJobs(call, never_prepare)
    p = jobs.start({"content": "proxies: []"})["job"]
    await entered.wait()
    cancel = asyncio.create_task(jobs.control({"action": "cancel", "id": p["id"]}))
    await asyncio.sleep(0)
    release.set()
    assert (await cancel)["job"]["state"] == "cancelled"
    assert trace == ["proxy.validate_profile", "pipe-ack"]


@pytest.fixture
def runtime_type(monkeypatch):
    import types

    # These are subprocess-pipe tests, not tool execution. No Core provider,
    # device or platform state is needed to load the runtime's definitions.
    if "lamtools_core.tool" not in sys.modules:
        monkeypatch.setitem(sys.modules, "lamtools_core.tool", types.SimpleNamespace(ToolResult=object))
    location = (Path(__file__).resolve().parents[1] / "src/lamtools_core/plugins/bundled/"
                "network-exploration/backend.py")
    spec = importlib.util.spec_from_file_location("easynet_runtime_fixture", location)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.NetworkRuntime


@pytest.mark.asyncio
async def test_page_disconnect_drains_sent_rpc_but_skips_unsent_rpc(runtime_type):
    import json

    class Pipe:
        returncode = None
        closed = False

        def __init__(self):
            self.stdin = self.stdout = self
            self.sent = asyncio.Event()
            self.release_first = asyncio.Event()
            self.rows = []

        def write(self, raw):
            self.rows.append(json.loads(raw))
            self.sent.set()

        async def drain(self):
            return None

        async def readline(self):
            row = self.rows[-1]
            if row["id"] == 1:
                await self.release_first.wait()
            return json.dumps({"id": row["id"], "result": {"method": row["method"]}}).encode() + b"\n"

        def close(self):
            self.closed = True

    pipe = Pipe()
    runtime = runtime_type.__new__(runtime_type)
    runtime.process = pipe
    runtime._lock = asyncio.Lock()
    runtime._sequence = 0
    runtime._protocol_failed = False
    first = asyncio.create_task(runtime._call_once("status", {}))
    await asyncio.wait_for(pipe.sent.wait(), 1)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    queued = asyncio.create_task(runtime._call_once("interfaces", {}))
    await asyncio.sleep(0)
    queued.cancel()
    with pytest.raises(asyncio.CancelledError):
        await queued
    assert len(pipe.rows) == 1 and not pipe.closed
    next_call = asyncio.create_task(runtime._call_once("routes.current", {}))
    pipe.release_first.set()
    assert await asyncio.wait_for(next_call, 1) == {"method": "routes.current"}
    assert [row["id"] for row in pipe.rows] == [1, 2]
    assert not pipe.closed and not runtime._protocol_failed


@pytest.mark.asyncio
async def test_automatic_sidecar_restart_does_not_stop_subscription_job(runtime_type, monkeypatch):
    from types import SimpleNamespace

    runtime = runtime_type.__new__(runtime_type)
    runtime._context = object()
    runtime._last_restart = -1e10
    runtime._proxy_desired = False
    runtime.process = runtime._watchdog = runtime._job = None
    runtime._check_restored = lambda: None
    events = []

    async def stop_job():
        events.append("stop-job")

    async def start(context, *, preserve_subscriptions=False):
        assert context is runtime._context
        events.append(("start", preserve_subscriptions))

    runtime.start = start
    runtime._subscriptions = SimpleNamespace(stop=stop_job)
    monkeypatch.setitem(sys.modules, "lamtools_core.distribution", SimpleNamespace(clear_local_route=lambda owner: None))
    await runtime._restart_controller()
    assert events == [("start", True)]
    await runtime.stop()
    assert events == [("start", True), "stop-job"]


class InterruptedBody(httpx.AsyncByteStream):
    def __init__(self, first):
        self.first = first

    async def __aiter__(self):
        yield self.first
        raise httpx.ReadTimeout("synthesized missing tail")


@pytest.mark.asyncio
@pytest.mark.parametrize("validator", ["", 'W/"fixture"'])
async def test_partial_without_strong_validator_restarts_whole_body(jobs_module, monkeypatch, validator):
    requests = []

    def handler(request):
        requests.append(request)
        assert "range" not in request.headers
        if len(requests) == 1:
            headers = {"content-length": "9", "accept-ranges": "bytes"}
            if validator:
                headers["etag"] = validator
            return httpx.Response(200, headers=headers, stream=InterruptedBody(b"OLD"))
        return httpx.Response(200, content=b"complete!")

    monkeypatch.setattr(jobs_module, "httpx_client_kwargs",
                        lambda _: {"transport": httpx.MockTransport(handler), "trust_env": False})
    p = jobs_module.Progress("fixture")
    assert await jobs_module.fetch_subscription("https://fixture.invalid/source", p) == "complete!"
    assert len(requests) == p.attempt == 2 and p.received_bytes == 9
    assert p.recovery == "restart" and p.continued_from == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["valid-range", "server-ignored", "changed-etag", "wrong-offset"])
async def test_only_an_exact_matching_range_can_append(jobs_module, monkeypatch, mode):
    requests = []

    def handler(request):
        requests.append(request)
        which = len(requests)
        if which == 1:
            return httpx.Response(200, stream=InterruptedBody(b"safe"),
                                  headers={"content-length":"9", "accept-ranges":"bytes", "etag":'"fixture"'})
        if which == 2:
            assert request.headers.get("range") == "bytes=4-"
            assert request.headers.get("if-range") == '"fixture"'
            if mode == "server-ignored":
                return httpx.Response(200, content=b"new whole")
            return httpx.Response(206, content=b"-body", headers={
                "content-range": ("bytes 3-8/9" if mode == "wrong-offset" else "bytes 4-8/9"),
                "etag": ('"changed"' if mode == "changed-etag" else '"fixture"'),
            })
        assert "range" not in request.headers and "if-range" not in request.headers
        return httpx.Response(200, content=b"new whole")

    opts = {"transport": httpx.MockTransport(handler), "trust_env": False}
    monkeypatch.setattr(jobs_module, "httpx_client_kwargs", lambda _: opts)
    monkeypatch.setattr(jobs_module, "alternative_proxy", lambda _: None)
    p = jobs_module.Progress("fixture")
    result = await jobs_module.fetch_subscription("https://fixture.invalid/sub", p)
    if mode == "valid-range":
        assert result == "safe-body" and len(requests) == 2
        assert p.recovery == "resume" and p.continued_from == 4
    else:
        assert result == "new whole"
        assert len(requests) == (2 if mode == "server-ignored" else 3)
        assert p.continued_from == 0


@pytest.mark.asyncio
async def test_manual_http_error_is_not_retried_and_never_reaches_alternative_proxy(jobs_module, monkeypatch):
    count = 0

    def unavailable(request):
        nonlocal count
        count += 1
        return httpx.Response(503)

    monkeypatch.setattr(jobs_module, "httpx_client_kwargs",
                        lambda _: {"transport": httpx.MockTransport(unavailable), "trust_env": False})
    monkeypatch.setattr(jobs_module, "alternative_proxy",
                        lambda _: pytest.fail("HTTP error cannot switch egress"))
    with pytest.raises(jobs_module.ImportFailure) as failure:
        await jobs_module.fetch_subscription("https://fixture.invalid/sub", jobs_module.Progress("fixture"))
    assert failure.value.code == "http" and count == 1


@pytest.mark.asyncio
async def test_last_retry_can_use_configured_alternative_and_not_direct(jobs_module, monkeypatch):
    routes = []

    def primary(request):
        routes.append("primary")
        raise httpx.ReadTimeout("first proxy stalled")

    def alternative(request):
        routes.append("configured-secondary")
        return httpx.Response(200, content=b"subscription")

    monkeypatch.setattr(jobs_module, "httpx_client_kwargs",
                        lambda _: {"transport": httpx.MockTransport(primary), "trust_env": False})
    monkeypatch.setattr(jobs_module, "alternative_proxy",
                        lambda _: {"transport": httpx.MockTransport(alternative), "trust_env": False})
    p = jobs_module.Progress("fixture")
    assert await jobs_module.fetch_subscription("https://fixture.invalid/sub", p) == "subscription"
    assert routes == ["primary", "primary", "configured-secondary"] and p.attempt == 3


def test_subscription_alternative_is_configured_proxy_only(monkeypatch):
    from types import SimpleNamespace
    path = Path(__file__).resolve().parents[1] / "src/lamtools_core/config/network.py"
    spec = importlib.util.spec_from_file_location("lamtools_core.config.network_subscription_fixture", path)
    network = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "lamtools_core.config.settings_store",
                        SimpleNamespace(get_setting=lambda _: None))
    spec.loader.exec_module(network)
    easy = "http://127.0.0.1:17890"
    system = "http://127.0.0.1:9001"
    direct = "https://source.example.test/sub"
    monkeypatch.setattr(network, "easynet_routes", lambda: (easy, ""))
    monkeypatch.setattr(network, "system_proxy", lambda: ({"https": system}, ""))
    assert [item["proxy"] for item in network.httpx_route_candidates(direct, system_alternative=True)] == [easy, system]
    assert [item["proxy"] for item in network.httpx_route_candidates(direct)] == [easy]
    monkeypatch.setattr(network, "system_proxy", lambda: ({"https": system}, "*.example.test"))
    assert [item["proxy"] for item in network.httpx_route_candidates(direct, system_alternative=True)] == [easy]
    monkeypatch.setattr(network, "system_proxy", lambda: ({"https": easy}, ""))
    assert [item["proxy"] for item in network.httpx_route_candidates(direct, system_alternative=True)] == [easy]
    monkeypatch.setattr(network, "get_setting", lambda _: {"proxy": "http://127.0.0.1:9002"})
    assert [item["proxy"] for item in network.httpx_route_candidates(direct, system_alternative=True)] == [
        "http://127.0.0.1:9002",
    ]
