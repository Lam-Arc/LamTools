from __future__ import annotations

import asyncio
import httpx
import pytest
from lamtools_core.local_models import hub, online_catalog


def test_recommendations_invariant_to_live_resources_and_agent_context():
    hardware = dict(ramMiB=32768, vramMiB=12288, gpu="RTX 4070 SUPER", vulkan=True, storageBytes=500_000_000_000)
    full = hub.hardware_recommendations({**hardware, "ramFreeMiB": 30000, "vramFreeMiB": 10000})
    busy = hub.hardware_recommendations({**hardware, "ramFreeMiB": 1500, "vramFreeMiB": 100})
    assert full == busy and len(full) == 3
    assert full == hub.hardware_recommendations({**hardware, "vulkan": False, "gpu": "other", "driver": "outdated"})
    assert [r["aaScore"] for r in full] == sorted([r["aaScore"] for r in full], reverse=True)
    assert all(r["context"] >= 100_000 for r in full)
    assert hub.hardware_recommendations({**hardware, "storageBytes": 1}) == []
    assert all(r["id"] != "tide-compact" for r in hub.hardware_recommendations({**hardware, "vramMiB": 4096}))
    assert full[0]["id"] == "tide-compact"
    assert all(x["context"] >= hub.AGENT_MIN for x in full)
    assert len({x["repo"] for x in full}) == len(full)
    assert hub.hardware_recommendations({}) == []


def test_independent_sources_and_cursor(monkeypatch):
    calls = []
    async def get(url, params=None):
        calls.append((url, params))
        if "huggingface" in url:
            return [{"id":"community/Unknown-Model", "downloads":19}], httpx.Response(200, headers={"Link": '<https://huggingface.co/api/models?cursor=next-value>; rel="next"'})
        return {"data":{"models":[{"id":"any/Model","downloads":5}],"total_count":50}}, httpx.Response(200)
    monkeypatch.setattr(online_catalog,"_get",get)
    hf=asyncio.run(online_catalog.search("huggingface", "unknown", "first"))
    ms=asyncio.run(online_catalog.search("modelscope", "任意", 2))
    assert hf["next"] == "next-value" and hf["items"][0]["nativeContext"] is None
    assert hf["items"][0]["repo"] == "community/Unknown-Model"
    assert ms["next"] == 3 and calls[1][1]["page_number"] == 2
    assert calls[0][1]["cursor"] == "first" and calls[1][1]["search"] == "任意"


def test_actual_artifact_names_metadata_and_exact_hf_revision(monkeypatch):
    async def get(url, params=None):
        if url.endswith("config.json"):
            return {"text_config":{"max_position_embeddings":1048576}},httpx.Response(200)
        return {"id":"community/Model", "sha":"123abc", "siblings":[
            {"rfilename":"model-00001-of-00002.gguf", "size":10, "lfs":{"sha256":"digest"}},
            {"rfilename":"model-00002-of-00002.gguf", "size":20},
            {"rfilename":"config.json", "size":30}]},httpx.Response(200)
    monkeypatch.setattr(online_catalog,"_get",get)
    row=asyncio.run(online_catalog.detail("huggingface","community/Model"))
    assert row["nativeContext"] == 1048576 and row["revision"] == "123abc"
    assert row["files"][0]["format"] == "GGUF" and row["files"][0]["sha256"] == "digest"
    assert row["files"][1]["url"] == "https://huggingface.co/community/Model/resolve/123abc/model-00002-of-00002.gguf"
    assert row["files"][1]["sha256"] is None
    assert online_catalog.resolve_link(row["files"][1]["url"]) == {"provider":"huggingface","repo":"community/Model","revision":"123abc","file":"model-00002-of-00002.gguf"}


def test_modelscope_resolves_branch_to_commit_and_lists_actual_files(monkeypatch):
    async def get(url, params=None):
        if url.endswith("/revisions"):
            return {"Data":{"RevisionMap":{"Branches":[{"Revision":"master","Sha":"commit"}]}}},httpx.Response(200)
        if url.endswith("/repo/files"):
            assert params["Revision"] == "commit"
            return {"Data":{"Files":[{"Path":"weights/unspecified.strata","Size":1337,"Sha256":"digest","Type":"blob"},{"Path":"dir","Type":"tree"}]}},httpx.Response(200)
        return {"data":{"id":"community/Model"}},httpx.Response(200)
    monkeypatch.setattr(online_catalog,"_get",get)
    row=asyncio.run(online_catalog.detail("modelscope","community/Model"))
    assert row["revision"] == "commit" and len(row["files"]) == 1
    assert row["files"][0]["url"] == "https://modelscope.cn/models/community/Model/resolve/commit/weights/unspecified.strata"
    assert row["files"][0]["format"] == "Strata" and row["nativeContext"] is None


def test_modelscope_link_branch_resolves_to_immutable_revision(monkeypatch):
    async def get(url,params=None):
        if url.endswith("/revisions"):
            return {"Data":{"RevisionMap":{"Branches":[{"Revision":"master","Sha":"a"*40}]}}},httpx.Response(200)
        if url.endswith("/repo/files"):
            assert params["Revision"]=="a"*40
            return {"Data":{"Files":[{"Path":"model.gguf","Size":5,"Type":"blob"}]}},httpx.Response(200)
        return {"data":{"id":"community/Model"}},httpx.Response(200)
    monkeypatch.setattr(online_catalog,"_get",get)
    row=asyncio.run(online_catalog.detail("modelscope","community/Model","master"))
    assert row["revision"]=="a"*40 and "/resolve/"+row["revision"]+"/" in row["files"][0]["url"]

def test_hardware_recommendation_does_not_depend_on_installed_tide_component(tmp_path, monkeypatch):
    from lamtools_core.local_models import runtime, tide_compact
    import asyncio
    device = {"gpu": "RTX 4070 SUPER", "vulkan": True, "ramMiB": 32336, "vramMiB": 12282}
    monkeypatch.setattr(runtime, "device_snapshot", lambda: device)
    monkeypatch.setattr(runtime, "disk_media", lambda _: "ssd")
    monkeypatch.setattr(tide_compact, "bundle_exe", lambda: tmp_path / "missing-tide.exe")
    monkeypatch.setattr(tide_compact, "gpu_snapshot", lambda: tide_compact.Gpu(8, 9, 12282, 100, "621.47"))
    manager = runtime.DesktopModels(tmp_path)
    manager.enabled = True
    monkeypatch.setattr(manager, "_hub_catalog", lambda: [])
    asyncio.run(manager._refresh_device(force=True))
    status = manager._status()
    assert not status["tideCompact"]["available"] and not status["tideCompact"]["canImport"]
    assert "Tide" in status["tideCompact"]["message"]
    assert status["recommendations"][0]["id"] == "tide-compact"
    assert status["recommendations"][0]["context"] == 262144
