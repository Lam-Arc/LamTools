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

    async def probe(mirror, model):
        history.append(("probe", mirror, model.filename))
        assert model is tide.MODEL
        return "online" if mirror else "offline"

    async def acquire(root, model, mirror, progress):
        history.append(("download", mirror, model.filename, model.digest))
        if not mirror:
            raise httpx.ConnectTimeout("official network path unreachable")
        return root / model.filename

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

    async def probe(mirror, model):
        probed.append(mirror)
        return "online"

    async def acquire(root, model, mirror, _progress):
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
