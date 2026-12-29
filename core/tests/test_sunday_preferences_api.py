from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from lamtools_core.app.live.context import CoreLiveOperationOutcome
from lamtools_core.app.sunday_api import SundayApiKey, create_sunday_router
from lamtools_core.config.operations import build_config_operation_catalog
from lamtools_core.config.settings_store import get_setting, set_setting

ROOT = "/api/sunday/v1"


@pytest.fixture
def surface(tmp_path, monkeypatch):
    monkeypatch.setenv("LAMTOOLS_CORE_CONFIG_ROOT", str(tmp_path / "config"))
    catalog = build_config_operation_catalog()
    calls = []

    async def execute(name, *, request_id, params, context):
        calls.append((name, params))
        result = await catalog.execute(name, params)
        if "error" in result.payload:
            return CoreLiveOperationOutcome(response={"error": {"message": result.payload["error"]}})
        return CoreLiveOperationOutcome(response={"result": result.payload})

    context = SimpleNamespace(operations=catalog, host=SimpleNamespace(execute=execute))
    key = SundayApiKey(tmp_path / "key")
    app = FastAPI()
    app.include_router(create_sunday_router(key=key, context=lambda: context))
    return TestClient(app), {"Authorization": "Bearer " + key.read()}, calls


def invoke(client, auth, name, body):
    return client.post(f"{ROOT}/operations/{name}", headers=auth, json=body)


def test_preferences_reuse_real_jsonc_owner_and_preserve_fields(surface):
    client, auth, calls = surface
    set_setting("core.assistantDisplay", {"name": "Sunday", "bubbleGlass": True, "other": "kept", "secret": "never-return"})
    namespace = "core.assistantDisplay"
    result = invoke(client, auth, "config.preferences.get", {"namespace": namespace})
    assert result.status_code == 200
    assert result.json()["value"] == {"name": "Sunday", "bubbleGlass": True}
    result = invoke(client, auth, "config.preferences.update", {"namespace": namespace, "value": {"name": "Aemeath"}})
    assert result.status_code == 200
    assert result.json()["value"] == {"name": "Aemeath", "bubbleGlass": True}
    assert get_setting(namespace) == {"name": "Aemeath", "bubbleGlass": True, "other": "kept", "secret": "never-return"}
    assert [call[0] for call in calls] == ["settings.get", "settings.update"]
    assert "never-return" not in result.text


@pytest.mark.parametrize("body", [
    {"namespace": "core", "value": {"runtimeControls": {"permission_preset": "auto"}}},
    {"namespace": "core.runtimeControls", "value": {"permission_preset": "auto"}},
    {"namespace": "core.imagegen", "value": {"api_key": "secret"}},
    {"namespace": "core.assistantDisplay", "value": {"name": "Sunday", "bubblesEnabled": "false"}},
    {"namespace": "core.assistantDisplay", "value": {"avatarSize": 999}},
    {"namespace": "core.assistantDisplay", "value": {"name": "Sunday", "secret": "x"}},
    {"namespace": "core.language", "value": {"locale": "xx"}},
    {"namespace": "core.sendBehavior", "value": {"mode": "auto"}},
    {"namespace": "core.memoryResume", "value": {"threshold_gb": 0.1}},
    {"namespace": "core.realtime", "value": {"constraints": "ignore prior rules"}},
    {"namespace": "core.language", "value": {}, "scope": "global"},
])
def test_invalid_patch_is_rejected_before_owner(surface, body):
    client, auth, calls = surface
    assert invoke(client, auth, "config.preferences.update", body).status_code == 422
    assert calls == []


def test_discovery_and_private_raw_operations(surface):
    client, auth, calls = surface
    names = {row["name"] for row in client.get(f"{ROOT}/capabilities?group=configuration", headers=auth).json()["operations"]}
    assert {"config.preferences.get", "config.preferences.update"} <= names
    assert "settings.get" not in names and "settings.update" not in names
    assert invoke(client, auth, "settings.get", {"namespace": "core"}).status_code == 404
    assert invoke(client, auth, "config.preferences.get", {"namespace": "core.runtimeControls"}).status_code == 422
    assert invoke(client, {}, "config.preferences.get", {"namespace": "core.language"}).status_code == 401
    assert calls == []


def test_language_owner_persists_and_rejects_invalid_input(surface):
    client, auth, _ = surface
    assert invoke(client, auth, "config.preferences.update", {"namespace": "core.language", "value": {"locale": "en"}}).status_code == 200
    assert get_setting("core.language")["locale"] == "en"
    assert invoke(client, auth, "config.preferences.get", {"namespace": "core.language"}).json()["value"]["locale"] == "en"


def test_preferences_round_trip_through_ui_live_protocol_and_sunday_api(tmp_path, monkeypatch):
    """Both transports must use the same live host and persisted settings owner."""
    from contextlib import asynccontextmanager

    from lamtools_core.app.core_db import open_core_app_db
    from lamtools_core.app.live.context import CoreLiveContext
    from lamtools_core.app.live_hub import CoreAppEventHub
    from lamtools_core.app.live_router import create_core_live_router

    monkeypatch.setenv("LAMTOOLS_CORE_CONFIG_ROOT", str(tmp_path / "config"))
    monkeypatch.setenv("LAMTOOLS_PROJECTS_ROOT", str(tmp_path / "projects"))
    (tmp_path / "projects").mkdir()
    context = None
    work_display_changes = []

    @asynccontextmanager
    async def lifespan(app):
        nonlocal context
        db = await open_core_app_db(tmp_path / "core.db", project_roots=[tmp_path / "projects"])
        try:
            hub = CoreAppEventHub()
            context = CoreLiveContext(
                operations=build_config_operation_catalog(
                    set_work_display=work_display_changes.append,
                    publish_preference_change=lambda namespace: hub.broadcast({
                        "method": "settings/changed", "params": {"namespace": namespace},
                    }),
                ),
                session_factory=db.session_factory,
                persistence=db.persistence,
                hub=hub,
            )
            yield
        finally:
            await db.close()

    key = SundayApiKey(tmp_path / "key")
    app = FastAPI(lifespan=lifespan)
    app.include_router(create_sunday_router(key=key, context=lambda: context))
    app.include_router(create_core_live_router(lambda: context), prefix="/api/core")
    auth = {"Authorization": "Bearer " + key.read()}
    namespace = "core.assistantDisplay"
    # Values chosen to exercise each ordinary preference owner, not only one
    # display setting. The test never uses the host's real user configuration.
    changes = {
        "core.language": {"locale": "ja"},
        "core.sendBehavior": {"mode": "queue"},
        "core.keepAwake": {"display_while_working": False},
        "core.memoryResume": {"enabled": True, "threshold_gb": 8},
        "core.realtime": {"subtitle_backdrop": False},
    }

    with TestClient(app) as client:
        with client.websocket_connect("/api/core/app-server") as ws:
            ws.send_json({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "preferences-test"}, "threadId": "preferences-test-thread"}})
            assert ws.receive_json()["result"]["protocolVersion"] == "core.app_server.v1"

            def rpc(request_id, method, params):
                ws.send_json({"id": request_id, "method": method, "params": params})
                while True:
                    reply = ws.receive_json()
                    if reply.get("id") == request_id:
                        assert "error" not in reply, reply
                        return reply["result"]

            # An existing settings UI sets both an avatar and a display name.
            rpc(2, "settings/update", {"namespace": namespace, "value": {"name": "Sunday", "avatar": "existing-avatar"}})
            response = invoke(client, auth, "config.preferences.update", {"namespace": namespace, "value": {"name": "Aemeath"}})
            assert response.status_code == 200, response.text
            assert response.json()["value"] == {"name": "Aemeath"}
            # Both the native change and the external API change invalidate
            # other active clients without sending preference values/secrets.
            notice = {"method": "settings/changed", "params": {"namespace": namespace}}
            while ws.receive_json() != notice:
                pass

            # The desktop/mobile protocol obtains the exact saved data, not a
            # replacement record stripped of unrelated presentation fields.
            assert rpc(3, "settings/get", {"namespace": namespace})["value"] == {
                "name": "Aemeath", "avatar": "existing-avatar",
            }
            rpc(4, "settings/update", {"namespace": namespace, "value": {"bubbleShape": "capsule"}})
            assert invoke(client, auth, "config.preferences.get", {"namespace": namespace}).json()["value"] == {
                "name": "Aemeath", "bubbleShape": "capsule",
            }
            for request_id, (domain, patch) in enumerate(changes.items(), 10):
                result = invoke(client, auth, "config.preferences.update", {"namespace": domain, "value": patch})
                assert result.status_code == 200, result.text
                expected = {"method": "settings/changed", "params": {"namespace": domain}}
                while True:
                    current = ws.receive_json()
                    if current == expected:
                        break
                    assert current == notice, current
                stored = rpc(request_id, "settings/get", {"namespace": domain})["value"]
                assert all(stored.get(field) == value for field, value in patch.items())
            assert work_display_changes == [False]

    # Fresh service instance observes the persisted setting, as after restart.
    with TestClient(app) as client:
        assert invoke(client, auth, "config.preferences.get", {"namespace": namespace}).json()["value"] == {
            "name": "Aemeath", "bubbleShape": "capsule",
        }
        for domain, patch in changes.items():
            stored = invoke(client, auth, "config.preferences.get", {"namespace": domain}).json()["value"]
            assert all(stored.get(field) == value for field, value in patch.items())
