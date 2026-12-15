"""Regression at the published Tide cold bootstrap seams (no real download)."""
import asyncio
import dataclasses
import hashlib
from pathlib import Path

import httpx
import pytest

from lamtools_core.local_models import assets, hf_download, tide_compact as tide


def test_tide_cold_download_uses_reachable_existing_mirror_at_same_pins(tmp_path, monkeypatch):
    history = []

    async def probe(mirror, model, sources=None):
        history.append(("probe", mirror, model.filename))
        assert model is tide.MODEL
        return "online" if mirror else "offline"

    async def acquire(root, model, mirror, progress, *, wait_on_limit=False):
        assert wait_on_limit
        history.append(("download", mirror, model.filename, model.digest))
        if not mirror:
            raise httpx.ConnectTimeout("official network path unreachable")
        return root / model.filename

    async def other_offline(model, revision):
        return False

    monkeypatch.setattr(hf_download, "probe_modelscope", other_offline)
    monkeypatch.setattr(hf_download, "probe", probe)
    monkeypatch.setattr(hf_download, "acquire", acquire)
    result = asyncio.run(tide.acquire_models(tmp_path, None, lambda *_: None))
    assert [m[1] for m in history if m[0] == "probe"] == [False, True]
    assert [m[1:] for m in history if m[0] == "download"] == [
        (True, m.filename, m.digest) for m in (tide.MODEL, tide.PLE, *tide.TOKENIZER)
    ]
    assert result[0].name == tide.MODEL.filename


def test_tide_existing_pins_do_not_use_network(tmp_path, monkeypatch):
    data = b"unrelated test bytes"
    dig = hashlib.sha256(data).hexdigest()
    for name in ("MODEL", "PLE"):
        m = dataclasses.replace(getattr(tide, name), size=len(data), digest=dig)
        monkeypatch.setattr(tide, name, m)
        f = tide.destination(tmp_path / tide.REF, m)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    monkeypatch.setattr(tide, "TOKENIZER", ())

    async def unexpected(*args, **kwargs):
        pytest.fail("no external route should be queried for complete cached pins")

    monkeypatch.setattr(hf_download, "probe", unexpected)
    monkeypatch.setattr(hf_download, "acquire", unexpected)
    assert len(asyncio.run(tide.acquire_models(tmp_path, None, lambda *_: None))) == 3


def test_official_component_transient_error_retries_without_partial_archive(tmp_path, monkeypatch):
    data = b"verified synthetic runtime bytes"
    url = "https://github.com/example/download/control.zip"
    monkeypatch.setitem(assets.ARCHIVES, "strata", (url, hashlib.sha256(data).hexdigest(), len(data)))
    attempts = []

    def response(req):
        attempts.append(req.url)
        if len(attempts) == 1:
            raise httpx.ReadTimeout("transient upstream failure", request=req)
        return httpx.Response(200, content=data, request=req)

    client = httpx.AsyncClient
    monkeypatch.setattr(assets.httpx, "AsyncClient", lambda **_: client(transport=httpx.MockTransport(response)))
    p = asyncio.run(assets.get_archive(tmp_path, "strata", lambda _: None))
    assert attempts == [httpx.URL(url), httpx.URL(url)]
    assert p.read_bytes() == data
    assert sorted(x.name for x in tmp_path.iterdir()) == ["control.zip"]

def test_tide_prefers_the_official_source_when_online(tmp_path, monkeypatch):
    probed = []

    async def probe(mirror, model, sources=None):
        probed.append(mirror)
        return "online"

    async def acquire(root, model, mirror, _progress, *, wait_on_limit=False):
        assert mirror is False
        return root / model.filename

    monkeypatch.setattr(hf_download, "probe", probe)
    monkeypatch.setattr(hf_download, "acquire", acquire)
    asyncio.run(tide.acquire_models(tmp_path, None, lambda *_: None))
    assert probed == [False]


def test_official_component_integrity_failure_does_not_retry(tmp_path, monkeypatch):
    data = b"expected-archive"
    url = "https://github.com/example/download/control.zip"
    monkeypatch.setitem(assets.ARCHIVES, "strata", (url, hashlib.sha256(data).hexdigest(), len(data)))
    called = []

    def response(req):
        called.append(req.url)
        return httpx.Response(200, content=b"?" * len(data), request=req)

    client = httpx.AsyncClient
    monkeypatch.setattr(assets.httpx, "AsyncClient", lambda **_: client(transport=httpx.MockTransport(response)))
    with pytest.raises(ValueError, match="组件校验"):
        asyncio.run(assets.get_archive(tmp_path, "strata", lambda _: None))
    assert called == [httpx.URL(url)]
    assert not list(tmp_path.iterdir())


def test_model_resume_keeps_valid_prefix_across_transient_gateway_error(tmp_path, monkeypatch):
    prefix = b"a" * hf_download._CHUNK
    tail = b"completed pinned model"
    data = prefix + tail
    pin = dataclasses.replace(tide.MODEL, size=len(data), digest=hashlib.sha256(data).hexdigest())
    part = tmp_path / "fresh-model.part"
    attempts = []

    class Interrupted(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield prefix
            raise httpx.ReadError("upstream interrupted an in-flight transfer")

    def response(req):
        attempts.append(req.headers.get("range"))
        if len(attempts) == 1:
            return httpx.Response(200, stream=Interrupted(), headers={"Content-Length": str(len(data))}, request=req)
        if len(attempts) == 2:
            return httpx.Response(502, request=req)
        return httpx.Response(206, content=tail, request=req, headers={
            "Content-Range": f"bytes {len(prefix)}-{len(data) - 1}/{len(data)}"
        })

    monkeypatch.setattr(hf_download, "_client", lambda _: httpx.AsyncClient(transport=httpx.MockTransport(response)))
    asyncio.run(hf_download._download(part, pin, True, lambda *_: None, wait_on_limit=True))
    assert attempts == [None, f"bytes={len(prefix)}-", f"bytes={len(prefix)}-"]
    assert part.read_bytes() == data


def test_model_uses_server_retry_after_before_contacting_the_source_again(tmp_path, monkeypatch):
    data = b"pinned model miniature"
    model = dataclasses.replace(tide.MODEL, size=len(data), digest=hashlib.sha256(data).hexdigest())
    calls = []
    waits = []

    async def wait(s):
        waits.append(s)

    def response(req):
        calls.append(req.url.host)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "73"}, request=req)
        assert waits == [73]
        return httpx.Response(200, content=data, request=req)

    monkeypatch.setattr(hf_download.asyncio, "sleep", wait)
    monkeypatch.setattr(hf_download, "_client", lambda _: httpx.AsyncClient(transport=httpx.MockTransport(response)))
    part = tmp_path / "fresh-model.part"
    asyncio.run(hf_download._download(part, model, True, lambda *_: None, wait_on_limit=True))
    assert calls == ["hf-mirror.com", "hf-mirror.com"]
    assert part.read_bytes() == data


def test_tide_prefers_verified_official_modelscope_before_unofficial_mirror(tmp_path, monkeypatch):
    async def hf_probe(mirror, model, sources=None):
        assert mirror is False
        return "offline"

    async def model_scope_check(model, revision):
        assert model is tide.MODEL and revision == tide.MODELSCOPE_REV
        return True

    async def grab(root, model, mirror, progress, *, wait_on_limit=False, modelscope_revision=None):
        assert mirror is False and wait_on_limit is True and modelscope_revision == tide.MODELSCOPE_REV
        return root / model.filename

    monkeypatch.setattr(hf_download, "probe", hf_probe)
    monkeypatch.setattr(hf_download, "probe_modelscope", model_scope_check)
    monkeypatch.setattr(hf_download, "acquire", grab)
    asyncio.run(tide.acquire_models(tmp_path, None, lambda *_: None))


def test_modelscope_download_uses_the_same_integrity_pin_and_rejects_foreign_redirect(tmp_path, monkeypatch):
    data = b"byte-identical model data"
    model = dataclasses.replace(tide.MODEL, size=len(data), digest=hashlib.sha256(data).hexdigest())
    requests = []
    valid = True

    def response(req):
        requests.append(req.url)
        if req.url.host == "www.modelscope.cn":
            assert tide.MODELSCOPE_REV in req.url.path
            target = "https://cdn-lfs-cn-1.modelscope.cn/pinned" if valid else "https://unrelated.invalid/pinned"
            return httpx.Response(302, headers={"Location": target}, request=req)
        return httpx.Response(200, content=data, request=req)

    monkeypatch.setattr(hf_download, "_client", lambda _: httpx.AsyncClient(transport=httpx.MockTransport(response)))
    p = asyncio.run(hf_download.acquire(tmp_path, model, False, lambda *_: None, modelscope_revision=tide.MODELSCOPE_REV))
    assert p.read_bytes() == data
    assert [u.host for u in requests] == ["www.modelscope.cn", "cdn-lfs-cn-1.modelscope.cn"]
    valid = False
    with pytest.raises(ValueError, match="不受信任"):
        asyncio.run(hf_download.acquire(tmp_path / "different", model, False, lambda *_: None,
                                        modelscope_revision=tide.MODELSCOPE_REV))
    assert requests[-1].host == "www.modelscope.cn"

def test_cuda_uses_seekable_gzip_and_extracts_only_pinned_files(tmp_path, monkeypatch):
    import hashlib
    import io
    import tarfile

    from lamtools_core.local_models import tide_compact as tide

    target = tmp_path / "unpacked"
    target.mkdir()
    dll = b"fake signed library bytes" * 8192
    files = {"unrelated-tool.exe": b"do not extract", "package/cuda/keep.dll": dll}
    archive = tmp_path / "runtime.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for name, content in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(content)
            tar.addfile(member, io.BytesIO(content))
    monkeypatch.setattr(tide, "DLLS", {"keep.dll": (len(dll), hashlib.sha256(dll).hexdigest())})
    real_open = tarfile.open
    modes = []

    def tracked_open(name, mode, *args, **kwargs):
        modes.append(mode)
        return real_open(name, mode, *args, **kwargs)

    monkeypatch.setattr(tide.tarfile, "open", tracked_open)
    tide._take_dlls(archive, target)
    assert modes == ["r:gz"]
    assert list(target.iterdir()) == [target / "keep.dll"]
    assert (target / "keep.dll").read_bytes() == dll



def test_managed_hdd_first_reply_budget_is_not_a_generic_idle_override(monkeypatch):
    from types import SimpleNamespace

    from lamtools_core.kernel.loop import CoreLoopKernel
    from lamtools_core.local_models import binding

    url = "http://127.0.0.1:53123/v1"
    model = "sunday-tide-compact"
    extra = {"local_runtime": "strata", "local_ref": "tide-compact-v1"}
    assert binding.first_reply_seconds(url, extra, model) is None
    ours = binding.LiveEndpoint("strata", "tide-compact-v1", url, model, "test", lambda: True, 720)
    monkeypatch.setattr(binding, "_live", ours)
    assert binding.first_reply_seconds(url, extra, model) == 720
    assert binding.first_reply_seconds("https://example.invalid/v1", extra, model) is None
    assert binding.first_reply_seconds(url, dict(extra, local_ref="other"), model) is None
    assert binding.first_reply_seconds(url, dict(extra, local_runtime="external"), model) is None
    assert binding.first_reply_seconds(url, extra, "other-model") is None
    kernel = object.__new__(CoreLoopKernel)
    kernel.llm_client = SimpleNamespace(config=SimpleNamespace(base_url=url, provider_extra=extra))
    kernel.policy = SimpleNamespace(model_stream_idle_timeout_seconds=180)
    req = SimpleNamespace(model=model)
    assert kernel._first_reply_deadline(req, 12.5) == 732.5
    for value in (None, 15, 360):
        kernel.policy.model_stream_idle_timeout_seconds = value
        assert kernel._first_reply_deadline(req, 12.5) is None
    monkeypatch.setattr(binding, "_live", binding.LiveEndpoint("strata", "tide-compact-v1", url, model,
                                                               "test", lambda: False, 720))
    assert binding.first_reply_seconds(url, extra, model) is None
    monkeypatch.setattr(binding, "_live", binding.LiveEndpoint("strata", "tide-compact-v1", url, model,
                                                               "test", lambda: True))
    assert binding.first_reply_seconds(url, extra, model) is None



def test_desktop_config_router_passes_only_the_actual_managed_route_budget(monkeypatch):
    from types import SimpleNamespace

    from lamtools_core.app.http_agent_app import CoreConfigRoutingLLMClient
    from lamtools_core.kernel.loop import CoreLoopKernel
    from lamtools_core.local_models import binding

    url = "http://127.0.0.1:53123/v1"
    model = "sunday-tide-compact"
    prefix = "provider-ref:" + model
    extra = {"local_runtime": "strata", "local_ref": "tide-compact-v1"}
    monkeypatch.setattr(binding, "_live", binding.LiveEndpoint("strata", "tide-compact-v1",
                                                               url, model, "test", lambda: True, 720))
    router = CoreConfigRoutingLLMClient(default_model_ref=prefix)
    assert not hasattr(router, "config")
    cfg = SimpleNamespace(base_url=url, model_id=model, provider_extra=extra)
    seen = []

    def resolve(ref):
        seen.append(ref)
        return cfg, {}

    monkeypatch.setattr(router, "resolve_route", resolve)
    kernel = object.__new__(CoreLoopKernel)
    kernel.llm_client = router
    kernel.policy = SimpleNamespace(model_stream_idle_timeout_seconds=180)
    assert kernel._first_reply_deadline(SimpleNamespace(model=prefix), 10) == 730
    assert seen == [prefix]
    cfg.base_url = "https://example.invalid/v1"  # same label, wrong actual route
    assert kernel._first_reply_deadline(SimpleNamespace(model=prefix), 10) is None
    cfg.base_url = url
    cfg.provider_extra = dict(extra, local_ref="different-local-instance")
    assert kernel._first_reply_deadline(SimpleNamespace(model=prefix), 10) is None
    monkeypatch.setattr(binding, "_live", None)
    seen.clear()
    assert kernel._first_reply_deadline(SimpleNamespace(model=prefix), 10) is None
    assert seen == []
