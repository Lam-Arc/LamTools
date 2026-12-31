"""Regression tests for provider creation and model enable/disable persistence."""
import asyncio
from uuid import uuid4

import pytest

from lamtools_core.config.model_group_store import ModelGroupStore
from lamtools_core.config.model_store import ModelConfig, ModelStore
from lamtools_core.config.operations import build_config_operation_catalog
from lamtools_core.config.provider_store import ProviderConfig, ProviderStore


@pytest.fixture
def isolated_save_root(tmp_path, monkeypatch):
    # user:“不要改别人要实现的功能”+(所有测试仅使用隔离的模拟配置，不接触真实模型或密钥。)
    root = tmp_path / "config"
    root.mkdir()
    monkeypatch.setenv("LAMTOOLS_CORE_CONFIG_ROOT", str(tmp_path))
    monkeypatch.setenv("LAMTOOLS_HOME", str(tmp_path / "legacy"))
    monkeypatch.setattr(ProviderStore, "_candidate_dirs", lambda self, work_root: [root / "providers"])
    monkeypatch.setattr(ModelStore, "_candidate_dirs", lambda self, work_root: [root / "models"])
    return root


def run(catalog, operation, payload):
    return asyncio.run(catalog.execute(operation, payload))


def create_provider(catalog, mode, name, **extra):
    provider = {"name": name, "base_url": "https://fixture.test/v1", "api_type": "openai", "api_key": "fixture", **extra}
    if mode == "direct":
        return run(catalog, "config.provider.create", provider)
    group = ModelGroupStore().create(f"Fixture-{uuid4().hex}")
    return run(catalog, "config.model.create_with_provider", {
        "group_id": group["group_id"], "model": {"model_id": "fixture-model"},
        "provider": {**provider, "mode": "new"},
    })


@pytest.mark.parametrize("mode", ["direct", "group"])
def test_case_only_provider_names_never_replace_existing(isolated_save_root, mode):
    catalog = build_config_operation_catalog()
    first = create_provider(catalog, mode, "MyCloud")
    assert first.status == "ok", first.payload
    first_path = isolated_save_root / "providers" / "MyCloud.jsonc"
    before = first_path.read_bytes()
    second = create_provider(catalog, mode, "mycloud")
    assert second.status == "ok", second.payload
    assert second.payload["provider"]["id"].casefold() != "mycloud"
    assert first_path.read_bytes() == before


@pytest.mark.parametrize("mode", ["direct", "group"])
@pytest.mark.parametrize("contents", ["{broken", '{"id": "different", "name": "Other"}'])
def test_unreadable_or_mismatched_provider_file_is_preserved(isolated_save_root, mode, contents):
    directory = isolated_save_root / "providers"
    directory.mkdir()
    path = directory / "MyCloud.jsonc"
    path.write_text(contents, encoding="utf-8")
    result = create_provider(build_config_operation_catalog(), mode, "mycloud")
    assert result.status == "ok", result.payload
    assert result.payload["provider"]["id"].casefold() != "mycloud"
    assert path.read_text(encoding="utf-8") == contents


def test_group_creation_failure_preserves_existing_case_variant(isolated_save_root, monkeypatch):
    store = ProviderStore()
    path = store.write(ProviderConfig(id="MyCloud", name="Original"), scope="global", work_root=None)
    before = path.read_bytes()
    def fail_write(*args, **kwargs):
        raise OSError("fixture write failure")
    monkeypatch.setattr(ModelStore, "write", fail_write)
    result = create_provider(build_config_operation_catalog(), "group", "mycloud")
    assert result.status == "error"
    assert path.read_bytes() == before
    assert list(path.parent.glob("*.jsonc")) == [path]


def test_invalid_model_rolls_back_new_provider(isolated_save_root):
    group = ModelGroupStore().create("Fixture")
    result = run(build_config_operation_catalog(), "config.model.create_with_provider", {
        "group_id": group["group_id"],
        "model": {"model_id": "fixture-model", "context_window": "not-a-number"},
        "provider": {"mode": "new", "name": "Fixture", "base_url": "https://fixture.test/v1"},
    })
    assert result.status == "error"
    assert not list((isolated_save_root / "providers").glob("*.jsonc"))
    assert not list((isolated_save_root / "models").glob("*.jsonc"))


def test_group_failure_rolls_back_only_new_files(isolated_save_root, monkeypatch):
    store = ProviderStore()
    path = store.write(ProviderConfig(id="MyCloud", name="Original"), scope="global", work_root=None)
    before = path.read_bytes()
    def conflict(*args, **kwargs):
        from lamtools_core.config.model_group_store import ModelGroupRevisionConflict
        raise ModelGroupRevisionConflict("fixture conflict")
    monkeypatch.setattr(ModelGroupStore, "set_members", conflict)
    result = create_provider(build_config_operation_catalog(), "group", "mycloud")
    assert result.status == "error"
    assert path.read_bytes() == before
    assert list(path.parent.glob("*.jsonc")) == [path]
    assert not list((isolated_save_root / "models").glob("*.jsonc"))


def test_rollback_preserves_concurrently_changed_provider(isolated_save_root, monkeypatch):
    def change_then_fail(*args, **kwargs):
        path = isolated_save_root / "providers" / "Fixture.jsonc"
        path.write_text("changed externally", encoding="utf-8")
        raise OSError("fixture failure")
    monkeypatch.setattr(ModelStore, "write", change_then_fail)
    result = create_provider(build_config_operation_catalog(), "group", "Fixture")
    assert result.status == "error"
    assert (isolated_save_root / "providers" / "Fixture.jsonc").read_text(encoding="utf-8") == "changed externally"


@pytest.mark.parametrize("contents", ["{broken", '{"id":"unrelated","name":"Unrelated"}'])
def test_update_never_overwrites_mismatched_target_file(isolated_save_root, contents):
    directory = isolated_save_root / "providers"
    directory.mkdir()
    (directory / "other-name.jsonc").write_text(
        '{"id":"fixture","name":"Fixture","base_url":"https://fixture.test/v1"}', encoding="utf-8"
    )
    target = directory / "fixture.jsonc"
    target.write_text(contents, encoding="utf-8")
    result = run(build_config_operation_catalog(), "config.provider.update", {
        "provider_id": "fixture", "name": "Updated",
    })
    assert result.status == "error"
    assert target.read_text(encoding="utf-8") == contents


def test_existing_provider_can_still_be_updated(isolated_save_root):
    store = ProviderStore()
    store.write(ProviderConfig(id="fixture", name="Original"), scope="global", work_root=None)
    result = run(build_config_operation_catalog(), "config.provider.update", {
        "provider_id": "fixture", "name": "Updated",
    })
    assert result.status == "ok", result.payload
    assert store.get_by_id("fixture").name == "Updated"


@pytest.mark.parametrize("mode", ["direct", "group"])
def test_generated_chinese_name_uses_valid_id_but_explicit_id_still_validated(isolated_save_root, mode):
    catalog = build_config_operation_catalog()
    result = create_provider(catalog, mode, "测试云")
    assert result.status == "ok", result.payload
    assert result.payload["provider"]["id"].isascii()
    invalid = create_provider(catalog, mode, "Another", id="测试云")
    assert invalid.status == "error"


@pytest.mark.parametrize("output_type", ["text", "image", "video", "audio"])
@pytest.mark.parametrize("operation", ["config.model.update", "config.models.upsert"])
def test_toggle_preserves_omitted_output_and_reasoning(isolated_save_root, output_type, operation):
    catalog = build_config_operation_catalog()
    from lamtools_core.app.http_agent_app import _register_model_operations
    from lamtools_core.app.operation_catalog import OperationCatalog
    if operation == "config.models.upsert":
        catalog = OperationCatalog()
        _register_model_operations(catalog, work_root=None)
    model = ModelConfig(id="fixture-record", model_id="fixture-model", provider="Fixture",
                        provider_id="fixture-provider", output_type=output_type, reasoning_effort="high")
    ModelStore().write(model, scope="global", work_root=None)
    for enabled in (False, True):
        result = run(catalog, operation, {"model_record_id": model.id, "model_id": model.model_id,
                                         "enabled": enabled})
        assert result.status == "ok", result.payload
        saved = ModelStore().get_by_id(model.id)
        assert (saved.enabled, saved.output_type, saved.reasoning_effort) == (enabled, output_type, "high")
    result = run(catalog, operation, {"model_record_id": model.id, "model_id": model.model_id,
                                     "output_type": "video", "reasoning_effort": "low"})
    assert result.status == "ok", result.payload
    saved = ModelStore().get_by_id(model.id)
    assert (saved.output_type, saved.reasoning_effort) == ("video", "low")
    result = run(catalog, operation, {"model_record_id": model.id, "model_id": model.model_id,
                                     "output_type": "", "reasoning_effort": "",
                                     "extra": {"output_type": "image"}})
    assert result.status == "ok", result.payload
    saved = ModelStore().get_by_id(model.id)
    assert (saved.output_type, saved.reasoning_effort) == ("text", "")
