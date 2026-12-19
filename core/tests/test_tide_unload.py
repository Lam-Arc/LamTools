from __future__ import annotations

import asyncio
from dataclasses import replace
import json
from types import SimpleNamespace

import httpx
import pytest

from lamtools_core.local_models import binding, tide_compact as tide, tide_service


@pytest.fixture
def parked(monkeypatch):
    calls, replies, owned = [], [], {"value": True}
    endpoint = binding.LiveEndpoint("strata", tide.REF, "http://127.0.0.1:30828/v1",
                                    tide.MODEL_ID, "unit-test-bearer", lambda: owned["value"])
    monkeypatch.setattr(binding, "_live", endpoint)
    d = tide_service.TideDeployment()
    d.lock = asyncio.Lock()
    d.endpoint = endpoint
    d.active = dict(engine="strata", ref=tide.REF, model=tide.MODEL_ID, port=30828, tide=True,
                    capability="multimodal")
    d.job = SimpleNamespace(owns=lambda port: owned["value"] and port == 30828,
                            close=lambda: pytest.fail("only weights may unload; do not close the job"))
    client = httpx.AsyncClient
    def fake_client(**kwargs):
        assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False
        def handle(request):
            calls.append(request)
            if not replies:
                pytest.fail("unload attempted for an unowned or stale endpoint")
            code, doc = replies.pop(0)
            return httpx.Response(code, json=doc)
        return client(transport=httpx.MockTransport(handle), **kwargs)
    monkeypatch.setattr(tide_service.httpx, "AsyncClient", fake_client)
    return d, endpoint, replies, calls, owned


def state(status="unloaded", **extra):
    return dict({"status":status, "service":"strata", "model":tide.MODEL_ID,
                 "loaded":False, "auto_load":True, "activity":{"in_flight":0}}, **extra)


def test_unload_keeps_same_provider_and_accepts_already_parked(parked):
    d, endpoint, replies, calls, _ = parked
    replies.extend([(200, state()), (200, state("not loaded"))])
    job, active = d.job, d.active
    assert asyncio.run(d.unload_tide_weights(endpoint))
    assert asyncio.run(d.unload_tide_weights(endpoint))
    req = calls[0]
    assert str(req.url) == "http://127.0.0.1:30828/v1/unload?wait=0"
    assert req.method == "POST" and req.headers["Authorization"] == "Bearer unit-test-bearer"
    assert json.loads(req.content) == {"model":tide.MODEL_ID}
    assert d.endpoint is endpoint and d.job is job and d.active is active
    assert binding.local_key(endpoint.base_url,
        {"local_runtime":"strata", "local_ref":tide.REF}, tide.MODEL_ID) == endpoint.key


def test_unload_never_touches_stale_unowned_or_non_tide_runtime(parked, monkeypatch):
    d, endpoint, _, calls, owned = parked
    assert not asyncio.run(d.unload_tide_weights(None))
    assert not asyncio.run(d.unload_tide_weights(replace(endpoint)))
    owned["value"] = False
    assert not asyncio.run(d.unload_tide_weights(endpoint))
    owned["value"] = True
    d.active["tide"] = False
    assert not asyncio.run(d.unload_tide_weights(endpoint))
    d.active["tide"] = True
    monkeypatch.setattr(binding, "_live", None)
    assert not asyncio.run(d.unload_tide_weights(endpoint))
    assert not calls


@pytest.mark.parametrize("code,reply", [
    (409, {"error":{"type":"model_busy"}}),
    (200, state("unsupported")),
    (200, state(loaded=True)),
    (200, state(model="not-tide")),
    (200, state(auto_load=False)),
    (200, state(activity={"in_flight":1})),
    (503, {"error":{"type":"server_error"}}),
])
def test_busy_or_unclear_status_never_counts_as_released(parked, code, reply):
    d, endpoint, replies, calls, _ = parked
    replies.append((code, reply))
    assert not asyncio.run(d.unload_tide_weights(endpoint))
    assert len(calls) == 1
