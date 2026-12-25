"""Provider status must describe the connection configuration that was probed."""
import asyncio
import json
from types import SimpleNamespace

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from lamtools_core.app.live.context import CoreLiveOperationOutcome
from lamtools_core.app.sunday_api import SundayApiKey, create_sunday_router
from lamtools_core.config import provider_probe
from lamtools_core.config.operations import build_config_operation_catalog
from lamtools_core.config.provider_store import ProviderConfig, ProviderStore


def fixture_api(tmp_path, monkeypatch):
    provider = ProviderConfig(id="fixture", name="Fixture", api_type="openai", base_url="https://fixture.test/v1", api_key="fixture-good")
    path = ProviderStore().write(provider, scope="global", work_root=None)
    calls = []

    def upstream(request):
        calls.append((request.url.host, request.headers.get("Authorization")))
        valid = request.url.host == "fixture.test" and request.headers.get("Authorization") == "Bearer fixture-good"
        return httpx.Response(200, json={"data": [{"id": "model"}]}) if valid else httpx.Response(401)

    monkeypatch.setattr(provider_probe, "httpx_client_kwargs", lambda _: {"transport": httpx.MockTransport(upstream)})
    catalog = build_config_operation_catalog()

    async def execute(name, *, request_id, params, context):
        result = await catalog.execute(name, params)
        assert result.status == "ok", result.payload
        return CoreLiveOperationOutcome(response={"result": result.payload})

    context = SimpleNamespace(operations=catalog, host=SimpleNamespace(execute=execute))
    key = SundayApiKey(tmp_path / "key")
    app = FastAPI()
    app.include_router(create_sunday_router(key=key, context=lambda: context))
    return app, {"Authorization": "Bearer " + key.read()}, calls, path


def test_key_changes_invalidate_success_and_failure_without_probing_on_status(tmp_path, monkeypatch, isolated_config_root):
    app, auth, calls, path = fixture_api(tmp_path, monkeypatch)
    with TestClient(app) as client:
        def rpc(name, body=None):
            response = client.post("/api/sunday/v1/operations/" + name, headers=auth, json=body or {})
            assert response.status_code == 200, response.text
            return response.json()
        def status():
            return rpc("config.providers.status")["providers"]["fixture"]
        def probe():
            return rpc("config.providers.probe", {"provider_ids": ["fixture"]})["providers"]["fixture"]
        def update(**patch):
            return rpc("config.provider.update", {"provider_id": "fixture", **patch})

        assert probe()["state"] == "ok"
        assert probe()["cached"] is True
        assert len(calls) == 1
        previous = provider_probe.source_revision(ProviderStore().get_by_id("fixture"))
        update(api_key="fixture-bad!")
        updated = provider_probe.source_revision(ProviderStore().get_by_id("fixture"))
        assert previous is not None and updated is not None
        assert previous[2] == updated[2] and previous != updated
        assert status()["state"] == "unknown"
        assert len(calls) == 1
        assert probe()["state"] == "unauthorized"
        assert len(calls) == 2
        update(api_key="fixture-good")
        assert status()["state"] == "unknown"
        assert probe()["state"] == "ok"
        assert len(calls) == 3
        update(base_url="https://other-fixture.test/v1")
        assert status()["state"] == "unknown"
        assert len(calls) == 3
        result = probe()
        assert result["state"] == "unauthorized"
        assert len(calls) == 4
        assert str(path) not in json.dumps(result)
        cache = provider_probe.cache_path().read_text(encoding="utf-8")
        assert "fixture-good" not in cache and "fixture-bad!" not in cache


def test_old_inflight_probe_cannot_overwrite_new_connection_result(tmp_path, monkeypatch, isolated_config_root):
    _, _, calls, _ = fixture_api(tmp_path, monkeypatch)
    original = provider_probe.probe_provider

    async def run():
        catalog = build_config_operation_catalog()
        old_started = asyncio.Event()
        release_old = asyncio.Event()

        async def delayed(provider):
            if provider.api_key == "fixture-good":
                old_started.set()
                await release_old.wait()
            return await original(provider)

        monkeypatch.setattr(provider_probe, "probe_provider", delayed)
        params = {"provider_ids": ["fixture"], "force": True}
        old = asyncio.create_task(catalog.execute("config.providers.probe", params))
        await old_started.wait()
        try:
            await catalog.execute("config.provider.update", {"provider_id": "fixture", "api_key": "fixture-bad!"})
            newer = await catalog.execute("config.providers.probe", params)
            assert newer.payload["providers"]["fixture"]["state"] == "unauthorized"
        finally:
            release_old.set()
            older = await old
        status = await catalog.execute("config.providers.status", {})
        assert status.payload["providers"]["fixture"]["state"] == "unauthorized"
        assert older.payload["providers"]["fixture"]["state"] != "ok"
        reused = await catalog.execute("config.providers.probe", {"provider_ids": ["fixture"]})
        assert reused.payload["providers"]["fixture"]["state"] == "unauthorized"
        assert len(calls) == 2

    asyncio.run(run())


def test_legacy_cache_is_unknown_until_an_explicit_probe(tmp_path, monkeypatch, isolated_config_root):
    app, auth, calls, _ = fixture_api(tmp_path, monkeypatch)
    import time
    provider_probe.save_cached_status({"fixture": {"state": "ok", "checked_at_epoch": time.time(), "model_count": 75}})
    with TestClient(app) as client:
        def request(name, body):
            response = client.post("/api/sunday/v1/operations/" + name, headers=auth, json=body)
            assert response.status_code == 200
            return response.json()["providers"]["fixture"]
        status = request("config.providers.status", {})
        assert status["state"] == "unknown" and status["model_count"] == 0
        assert not calls
        assert request("config.providers.probe", {"provider_ids": ["fixture"]})["state"] == "ok"
        assert len(calls) == 1


def test_same_id_other_scope_and_unmodified_other_provider(tmp_path, monkeypatch, isolated_config_root):
    _, _, calls, _ = fixture_api(tmp_path, monkeypatch)
    store = ProviderStore()
    base_url = "https://fixture.test/v1"
    project = tmp_path / "project"
    store.write(ProviderConfig(id="fixture", name="Project fixture", api_type="openai", base_url=base_url, api_key="fixture-bad!"), scope="project", work_root=str(project))
    store.write(ProviderConfig(id="other", name="Other", api_type="openai", base_url=base_url, api_key="fixture-good"), scope="global", work_root=None)

    async def run():
        global_catalog = build_config_operation_catalog()
        project_catalog = build_config_operation_catalog(work_root=project)
        async def probe(catalog, *ids, force=False):
            result = await catalog.execute("config.providers.probe", {"provider_ids": list(ids), "force": force})
            return result.payload["providers"]
        initial = await probe(global_catalog, "fixture", "other")
        assert initial["fixture"]["state"] == initial["other"]["state"] == "ok"
        assert len(calls) == 2
        result = await project_catalog.execute("config.providers.status", {})
        assert result.payload["providers"]["fixture"]["state"] == "unknown"
        assert result.payload["providers"]["other"]["state"] == "ok"
        assert (await probe(project_catalog, "fixture"))["fixture"]["state"] == "unauthorized"
        assert len(calls) == 3
        result = await probe(global_catalog, "fixture", "other")
        assert result["fixture"]["state"] == "ok"
        assert result["other"]["cached"] is True
        assert len(calls) == 4
        result = await probe(global_catalog, "other", force=True)
        assert not result["other"].get("cached")
        assert len(calls) == 5

    asyncio.run(run())


def test_cached_row_in_waiting_batch_does_not_report_superseded_status(tmp_path, monkeypatch, isolated_config_root):
    _, _, calls, _ = fixture_api(tmp_path, monkeypatch)
    ProviderStore().write(ProviderConfig(id="other", name="Other", api_type="openai", base_url="https://fixture.test/v1", api_key="fixture-good"), scope="global", work_root=None)
    original = provider_probe.probe_provider

    async def run():
        catalog = build_config_operation_catalog()
        started = asyncio.Event()
        release = asyncio.Event()
        await catalog.execute("config.providers.probe", {"provider_ids": ["fixture"]})

        async def delayed(provider):
            if provider.id == "other":
                started.set()
                await release.wait()
            return await original(provider)

        monkeypatch.setattr(provider_probe, "probe_provider", delayed)
        pending = asyncio.create_task(catalog.execute("config.providers.probe", {"provider_ids": ["fixture", "other"]}))
        await started.wait()
        try:
            await catalog.execute("config.provider.update", {"provider_id": "fixture", "api_key": "fixture-bad!"})
        finally:
            release.set()
            result = await pending
        assert result.payload["providers"]["other"]["state"] == "ok"
        assert result.payload["providers"]["fixture"]["state"] == "unknown"
        assert len(calls) == 2

    asyncio.run(run())


def test_provider_read_before_first_revision_check_cannot_be_labeled_as_new_config(tmp_path, monkeypatch, isolated_config_root):
    _, _, calls, _ = fixture_api(tmp_path, monkeypatch)
    store = ProviderStore()
    old = store.get_by_id("fixture")
    assert old is not None
    from dataclasses import replace
    store.write(replace(old, api_key="fixture-bad!"), scope="global", work_root=None)

    async def run():
        # Simulate a caller already holding the snapshot from list_sync when
        # an independent writer atomically replaces its file.
        result = await provider_probe.probe_providers([old], force=True)
        assert result["providers"]["fixture"]["state"] == "unknown"
        assert not calls
        fresh = store.get_by_id("fixture")
        assert fresh is not None
        result = await provider_probe.probe_providers([fresh])
        assert result["providers"]["fixture"]["state"] == "unauthorized"
        assert len(calls) == 1

    asyncio.run(run())


def test_project_override_added_during_probe_cannot_report_old_parent_connection(tmp_path, monkeypatch, isolated_config_root):
    _, _, calls, _ = fixture_api(tmp_path, monkeypatch)
    original = provider_probe.probe_provider
    work_root = tmp_path / "project"

    async def run():
        catalog = build_config_operation_catalog(work_root=work_root)
        started = asyncio.Event()
        release = asyncio.Event()

        async def delayed(provider):
            if provider.api_key == "fixture-good":
                started.set()
                await release.wait()
            return await original(provider)

        monkeypatch.setattr(provider_probe, "probe_provider", delayed)
        params = {"provider_ids": ["fixture"], "force": True}
        old = asyncio.create_task(catalog.execute("config.providers.probe", params))
        await started.wait()
        try:
            await catalog.execute("config.provider.update", {"provider_id": "fixture", "scope": "project", "api_key": "fixture-bad!"})
            newer = await catalog.execute("config.providers.probe", params)
            assert newer.payload["providers"]["fixture"]["state"] == "unauthorized"
        finally:
            release.set()
            older = await old
        assert older.payload["providers"]["fixture"]["state"] == "unauthorized"
        current = await catalog.execute("config.providers.status", {})
        assert current.payload["providers"]["fixture"]["state"] == "unauthorized"
        assert len(calls) == 2

    asyncio.run(run())


def test_file_replaced_during_provider_parse_is_not_bound_to_replacement(tmp_path, monkeypatch, isolated_config_root):
    _, _, calls, path = fixture_api(tmp_path, monkeypatch)
    from lamtools_core.config import provider_store
    original = provider_store.load_jsonc
    changed = False

    def replace_after_read(source):
        nonlocal changed
        data = original(source)
        if source == path and not changed:
            changed = True
            ProviderStore().write(ProviderConfig(id="fixture", name="Fixture", api_type="openai", base_url="https://fixture.test/v1", api_key="fixture-bad!"), scope="global", work_root=None)
        return data

    monkeypatch.setattr(provider_store, "load_jsonc", replace_after_read)
    store = ProviderStore()
    old = store.get_by_id("fixture")
    assert changed and old is not None
    assert old.api_key == "fixture-good"
    assert provider_probe.source_revision(old) is None
    assert store._cached_providers is None

    async def run():
        result = await provider_probe.probe_providers([old], force=True)
        assert result["providers"]["fixture"]["state"] == "unknown"
        assert not calls
        current = store.get_by_id("fixture")
        assert current is not None and current.api_key == "fixture-bad!"
        result = await provider_probe.probe_providers([current])
        assert result["providers"]["fixture"]["state"] == "unauthorized"
        assert len(calls) == 1

    asyncio.run(run())


def test_same_size_same_mtime_atomic_replacement_refreshes_long_lived_provider_store(tmp_path, monkeypatch, isolated_config_root):
    _, _, calls, path = fixture_api(tmp_path, monkeypatch)
    import os
    store = ProviderStore()
    initial = next(p for p in store.list_sync() if p.id == "fixture")
    assert initial.api_key == "fixture-good"
    assert next(p for p in store.list_sync() if p.id == "fixture") is initial
    previous = path.stat()
    replacement = path.with_name("fixture-replacement.tmp")
    replacement.write_bytes(path.read_bytes().replace(b"fixture-good", b"fixture-bad!"))
    os.utime(replacement, ns=(previous.st_atime_ns, previous.st_mtime_ns))
    os.replace(replacement, path)
    current = path.stat()
    assert (previous.st_size, previous.st_mtime_ns) == (current.st_size, current.st_mtime_ns)
    assert previous.st_ino != current.st_ino
    fresh = next(p for p in store.list_sync() if p.id == "fixture")
    assert fresh.api_key == "fixture-bad!"
    assert next(p for p in store.list_sync() if p.id == "fixture") is fresh
    result = asyncio.run(provider_probe.probe_providers([fresh]))
    assert result["providers"]["fixture"]["state"] == "unauthorized"
    assert len(calls) == 1


def test_static_invalid_provider_file_does_not_disable_stable_store_cache(tmp_path, monkeypatch, isolated_config_root):
    _, _, calls, path = fixture_api(tmp_path, monkeypatch)
    bad = path.with_name("invalid.jsonc")
    bad.write_text("{ malformed", encoding="utf-8")
    from lamtools_core.config import provider_store
    original = provider_store.load_jsonc
    parsed = []

    def count(source):
        parsed.append(source)
        return original(source)

    monkeypatch.setattr(provider_store, "load_jsonc", count)
    store = ProviderStore()
    first = store.list_sync()
    assert first and any(p.id == "fixture" for p in first)
    assert parsed.count(bad) == 1
    parsed.clear()
    second = store.list_sync()
    assert second == first
    assert not parsed and not calls
