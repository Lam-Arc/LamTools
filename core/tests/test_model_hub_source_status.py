from __future__ import annotations

from dataclasses import replace
import hashlib

import httpx
import pytest

from lamtools_core.local_models import runtime, hub, hf_download


PC = dict(gpu="RTX 4070 SUPER", vramMiB=12282, vramFreeMiB=9000, ramMiB=32300, ramFreeMiB=15000,
          commitFreeMiB=15300, vulkan=True, threads=16)
BLOB = b"GGUF\x03\x00\x00\x00" + bytes(range(256))


def small_model():
    return replace(hub.MODELS["smol135"], size=len(BLOB), digest=hashlib.sha256(BLOB).hexdigest())


def fake_client(monkeypatch, handler):
    def client(*_args, **_kwargs):
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False, follow_redirects=False)

    monkeypatch.setattr(hf_download, "_client", client)
    monkeypatch.setattr(hf_download, "asset_client", client)


@pytest.mark.asyncio
@pytest.mark.parametrize("change,expected", [
    ({"repo": "other/pinned"}, "denied"),
    ({"revision": "1" * 40}, "mismatch"),
    ({"filename": "other.gguf"}, "mismatch"),
    ({"size": len(BLOB) + 1}, "mismatch"),
])
async def test_hub_status_rechecks_distinct_pinned_file(tmp_path, monkeypatch, change, expected):
    original = small_model()
    calls = []

    def respond(req):
        calls.append(req.url)
        if req.url.path.startswith("/api/models/other/"):
            return httpx.Response(403)
        return httpx.Response(200, json={
            "id": original.repo, "sha": original.revision,
            "siblings": [{"rfilename": original.filename, "size": original.size,
                          "lfs": {"sha256": original.digest}}],
        })

    fake_client(monkeypatch, respond)
    monkeypatch.setattr(runtime, "device_snapshot", lambda: PC)
    monkeypatch.setitem(hub.MODELS, "smol135", original)
    manager = runtime.DesktopModels(tmp_path)
    manager.enabled = True
    args = {"action": "hub_status", "model": "smol135", "mirror": False}
    assert (await manager.action(args))["hubStatus"] == "online"
    assert (await manager.action(args))["hubStatus"] == "online"
    assert len(calls) == 1
    monkeypatch.setitem(hub.MODELS, "smol135", replace(original, **change))
    assert (await manager.action(args))["hubStatus"] == expected
    assert len(calls) == 2


