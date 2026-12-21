"""user:“优选一些模型启用，其他默认不启用”+(仅在首次保存配置时应用精选，不改已经保存的模型)。"""
from unittest.mock import AsyncMock

import pytest

from lamtools_core.config import provider_probe
from lamtools_core.config.model_selection import SCENE_CHAT, SCENE_MEMORY_NAMESPACE, scene_recent_models
from lamtools_core.config.model_store import ModelStore
from lamtools_core.config.operations import build_config_operation_catalog
from lamtools_core.config.settings_store import set_setting


@pytest.fixture
def setup(isolated_config_root, monkeypatch):
    probe = AsyncMock(return_value={"state": "ok"})
    monkeypatch.setattr(provider_probe, "probe_provider", probe)
    payload = {
        "preset_id": "fixture", "name": "Fixture", "base_url": "https://fixture.invalid/v1",
        "api_key": "fixture-only", "models": [
            {"model_id": "daily", "enabled": True, "is_default": True},
            {"model_id": "optional", "enabled": False},
        ],
    }
    from lamtools_core.app.http_agent_app import _register_model_operations
    from lamtools_core.app.operation_catalog import OperationCatalog
    catalog = build_config_operation_catalog()
    edits = OperationCatalog()
    _register_model_operations(edits, work_root=None)
    return catalog, payload, probe, edits


@pytest.mark.asyncio
async def test_repeated_template_and_refresh_preserve_existing_choice_and_scene(setup):
    cat, payload, probe, edits = setup
    first = await cat.execute("config.provider.create", payload)
    daily, optional = first.payload["models"]
    assert daily["enabled"] and not optional["enabled"]
    assert scene_recent_models(SCENE_CHAT) == [daily["id"]]
    for record in [daily, optional]:
        result = await edits.execute("config.models.upsert", {
            **record, "enabled": not record["enabled"], "is_default": record == optional,
        })
        assert result.status == "ok"
    set_setting(SCENE_MEMORY_NAMESPACE, {SCENE_CHAT: [optional["id"]]})
    edited = await cat.execute("config.provider.update", {
        "provider_id": "fixture", "name": "Edited", "models": [{"model_id": "new", "enabled": True}],
    })
    assert edited.status == "ok"
    second = await cat.execute("config.provider.create", payload)
    assert second.payload["provider"]["id"] == "fixture-2"
    assert [item["enabled"] for item in second.payload["models"]] == [True, False]
    assert scene_recent_models(SCENE_CHAT) == [optional["id"]]
    assert len(ModelStore().list_sync()) == 4
    assert ModelStore().get_sync(optional["id"]).is_default
    assert ModelStore().get_sync(optional["id"]).enabled
    assert not ModelStore().get_sync(daily["id"]).enabled
    probe.assert_not_awaited()


@pytest.mark.asyncio
async def test_onboarding_retry_cannot_seed_disabled_choice(setup):
    cat, payload, probe, edits = setup
    payload["onboarding_request_id"] = "201a858c-8894-4569-aa1b-d71b29289a14"
    first = await cat.execute("config.provider.create", payload)
    daily = first.payload["models"][0]
    assert scene_recent_models(SCENE_CHAT) == [daily["id"]]
    await edits.execute("config.models.upsert", {**daily, "enabled": False})
    set_setting(SCENE_MEMORY_NAMESPACE, {})
    retry = await cat.execute("config.provider.create", payload)
    assert retry.payload["models"][0]["enabled"] is False
    assert len(ModelStore().list_sync()) == 2
    assert not scene_recent_models(SCENE_CHAT)
    probe.assert_awaited_once()


@pytest.mark.asyncio
async def test_repeat_environment_import_does_not_reset_manual_name_default_or_disabled_model(setup, monkeypatch):
    cat, payload, probe, edits = setup
    for key, value in {"MODEL_ID": "daily", "PROVIDER_NAME": "Fixture", "BASE_URL": payload["base_url"],
                       "API_KEY": "fixture-only"}.items():
        monkeypatch.setenv("LAMTOOLS_LLM_" + key, value)
    first = await cat.execute("config.provider.create", payload)
    daily, optional = first.payload["models"]
    for record in [daily, optional]:
        result = await edits.execute("config.models.upsert", {
            **record, "display_name": "Mine", "enabled": record == optional, "is_default": record == optional,
        })
        assert result.status == "ok"
    for model in [daily, optional]:
        monkeypatch.setenv("LAMTOOLS_LLM_MODEL_ID", model["model_id"])
        imported = await cat.execute("config.import_env", {})
        assert imported.status == "ok"
        assert imported.payload["model"]["display_name"] == "Mine"
        assert imported.payload["model"]["enabled"] == (model == optional)
    assert len(ModelStore().list_sync()) == 2
    assert ModelStore().get_sync(optional["id"]).is_default
    probe.assert_not_awaited()
