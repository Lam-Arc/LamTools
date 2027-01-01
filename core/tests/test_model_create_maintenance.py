"""Exercise model creation and rollback through the two settings APIs."""
import asyncio
import json
import os
from pathlib import Path

import pytest

from lamtools_core.config.model_group_store import ModelGroupStore
from lamtools_core.config.model_store import ModelConfig, ModelStore
from lamtools_core.config.operations import build_config_operation_catalog
from lamtools_core.config.provider_store import ProviderConfig, ProviderStore


@pytest.fixture
def config(tmp_path, monkeypatch):
    # user:“优化现有的，但是不加新功能”+(用独立目录模拟已有文件，验证新建、编辑和失败回滚。)
    root = tmp_path / "config"
    (root / "models").mkdir(parents=True)
    monkeypatch.setenv("LAMTOOLS_CORE_CONFIG_ROOT", str(tmp_path))
    monkeypatch.setenv("LAMTOOLS_HOME", str(tmp_path / "legacy"))
    monkeypatch.setattr(ProviderStore, "_candidate_dirs", lambda self, work_root: [
        root / "providers", *([Path(work_root) / ".lam/config/providers"] if work_root else []),
    ])
    monkeypatch.setattr(ModelStore, "_candidate_dirs", lambda self, work_root: [
        root / "models", *([Path(work_root) / ".lam/config/models"] if work_root else []),
    ])
    return root


def save(config, entry, **extra):
    project = str(config.parent / "project")
    catalog = build_config_operation_catalog(work_root=project)
    if entry == "http":
        from lamtools_core.app.http_agent_app import _register_model_operations
        from lamtools_core.app.operation_catalog import OperationCatalog

        catalog = OperationCatalog()
        _register_model_operations(catalog, work_root=project)
        operation = "config.models.upsert"
    else:
        operation = "config.model.update" if "model_record_id" in extra else "config.model.create"
    if ProviderStore().get_by_id("mycloud") is None:
        ProviderStore().write(ProviderConfig(id="mycloud", name="Cloud"), scope="global", work_root=None)
    return asyncio.run(catalog.execute(operation, {
        "provider_id": "mycloud", "model_id": "fixture", "display_name": "新模型", **extra,
    }))


@pytest.mark.parametrize("entry", ["config", "http"])
@pytest.mark.parametrize("scope", ["global", "project"])
@pytest.mark.parametrize(("name", "contents"), [
    ("MyCloud-Fixture", '{"id":"MyCloud-Fixture","model_id":"old","notes":"旧模型"}'),
    ("mycloud-fixture", "{broken"),
    ("mycloud-fixture", '{"id":"different","model_id":"other"}'),
])
def test_create_keeps_existing_file(config, entry, scope, name, contents):
    directory = config / "models" if scope == "global" else config.parent / "project/.lam/config/models"
    directory.mkdir(parents=True, exist_ok=True)
    old = directory / f"{name}.jsonc"
    old.write_text(contents, encoding="utf-8")
    result = save(config, entry, scope=scope)
    assert result.status == "ok", result.payload
    assert old.read_bytes() == contents.encode("utf-8")
    data = json.loads((directory / "mycloud-fixture-2.jsonc").read_bytes().decode("utf-8"))
    assert (data["id"], data["display_name"]) == ("mycloud-fixture-2", "新模型")


@pytest.mark.parametrize("entry", ["config", "http"])
def test_edit_still_uses_exact_existing_record(config, entry):
    path = config / "models" / "legacy-name.jsonc"
    path.write_text('{"id":"MyCloud-Fixture","model_id":"old"}', encoding="utf-8")
    result = save(config, entry, model_record_id="MyCloud-Fixture")
    assert result.status == "ok", result.payload
    assert json.loads(path.read_text(encoding="utf-8"))["display_name"] == "新模型"
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize("entry", ["config", "http"])
def test_publish_race_never_overwrites_another_writer(config, entry, monkeypatch):
    target = config / "models" / "mycloud-fixture.jsonc"
    for function in ("rename" if os.name == "nt" else "link", "replace"):
        publish = getattr(os, function)

        def race(source, dest, *args, original=publish, **kwargs):
            if Path(dest) == target:
                target.write_bytes(b"concurrent data")
            return original(source, dest, *args, **kwargs)

        monkeypatch.setattr(os, function, race)
    result = save(config, entry)
    assert target.read_bytes() == b"concurrent data"
    assert result.status == "error"
    assert list(target.parent.iterdir()) == [target]


@pytest.mark.parametrize("changed", [False, True])
def test_group_failure_keeps_concurrent_edits_and_provider(config, monkeypatch, changed):
    old = config / "models" / "MyCloud-Fixture.jsonc"
    old.write_bytes(b'{"id":"MyCloud-Fixture","model_id":"old"}')
    before = old.read_bytes()
    group = ModelGroupStore().create("Fixture")

    def conflict(*args, **kwargs):
        if changed:
            path = config / "models" / "mycloud-fixture-2.jsonc"
            data = json.loads(path.read_text(encoding="utf-8"))
            path.write_text(json.dumps({**data, "notes": "edited"}), encoding="utf-8")
        raise OSError("fixture conflict")

    monkeypatch.setattr(ModelGroupStore, "set_members", conflict)
    result = asyncio.run(build_config_operation_catalog().execute("config.model.create_with_provider", {
        "group_id": group["group_id"], "model": {"model_id": "fixture"},
        "provider": {"mode": "new", "name": "mycloud", "base_url": "https://fixture.test/v1"},
    }))
    assert result.status == "error"
    assert old.read_bytes() == before
    model = ModelStore().get_by_id("mycloud-fixture-2")
    if changed:
        assert model and model.notes == "edited"
        assert ProviderStore().get_by_id(model.provider_id) is not None
    else:
        assert model is None
        assert not list((config / "providers").glob("*.jsonc"))


def test_group_snapshot_failure_after_commit_keeps_members(config, monkeypatch):
    store = ModelGroupStore()
    group = store.create("Fixture")
    snapshot = ModelGroupStore.snapshot

    def fail_reread(self, **kwargs):
        if json.loads(self.path.read_text(encoding="utf-8"))["memberships"]:
            raise OSError("read failure after commit")
        return snapshot(self, **kwargs)

    monkeypatch.setattr(ModelGroupStore, "snapshot", fail_reread)
    result = asyncio.run(build_config_operation_catalog().execute("config.model.create_with_provider", {
        "group_id": group["group_id"], "model": {"model_id": "fixture"},
        "provider": {"mode": "new", "name": "mycloud", "base_url": "https://fixture.test/v1"},
    }))
    assert result.status == "error"
    record = snapshot(store)["memberships"][0]["model_id"]
    model = ModelStore().get_by_id(record)
    assert model and ProviderStore().get_by_id(model.provider_id) is not None
    assert "已保存" in result.payload["error"]


@pytest.mark.parametrize("entry", ["config", "http"])
@pytest.mark.parametrize(("patch", "expected", "removed"), [
    ({"enabled": False}, {"enabled": False}, ()),
    ({"notes": "Updated"}, {"notes": "Updated"}, ()),
    ({"enabled": True, "is_default": False}, {"enabled": True, "is_default": False}, ()),
    ({"thinking": {"supported": False}}, {"thinking": {"supported": False, "budget": 0}}, ()),
    ({"thinking_budget": 123}, {"thinking": {"supported": True, "budget": 123}}, ()),
    ({"extra": {"request_body": {"style": "new"}}}, {"request_body": {"style": "new"}}, ()),
    ({"extra": {"output_type": "image", "pricing": {"input_per_1m": 2}}},
     {"output_type": "image", "pricing": {"input_per_1m": 2}}, ()),
    ({"notes": "", "display_name": "", "pricing": {}, "reasoning_effort": "",
      "extra": {"adapter_profile_id": "", "adapter_profile_override": {}, "request_body": {}, "reasoning": {}}},
     {"notes": "", "display_name": "", "adapter_profile_id": ""},
     ("reasoning_effort", "pricing", "adapter_profile_override", "request_body", "reasoning")),
    ({"model_id": "org/other", "provider_id": "other", "provider_name": "Other"},
     {"model_id": "org/other", "provider_id": "other", "provider": "Other"}, ()),
    ({"provider_id": "registered"}, {"provider_id": "registered", "provider": "Registered"}, ()),
    ({"provider_id": "mycloud", "notes": "keep name"}, {"notes": "keep name"}, ()),
    ({"provider_id": "", "provider": "", "temperature": None, "output_type": ""},
     {"provider": "", "temperature": 0.2, "output_type": "text"}, ("provider_id",)),
])
def test_partial_edit_changes_only_submitted_settings(config, entry, patch, expected, removed):
    # user:“不要改别人要实现的功能”+(按字段检查真实落盘内容，区分省略和明确清空。)
    model = ModelConfig(id="existing", provider="Cloud", provider_id="mycloud", model_id="fixture",
                        display_name="测试", notes="保留", temperature=0, thinking_supported=True, thinking_budget=0,
                        context_window=2048, max_output_tokens=1024, capability="multimodal",
                        enabled=patch.get("enabled") is False,
                        request_body={"style": "exact"}, reasoning={"effort": "high"}, output_type="audio",
                        pricing={"input_per_1m": 1, "currency": "USD"}, reasoning_effort="low",
                        adapter_profile_id="custom", adapter_profile_override={"request": {"headers": {"x": "y"}}},
                        managed_catalog_enabled=False)
    path = ModelStore().write(model, scope="global", work_root=None)
    ProviderStore().write(ProviderConfig(id="registered", name="Registered"), scope="global", work_root=None)
    before = json.loads(path.read_text(encoding="utf-8"))
    catalog = build_config_operation_catalog()
    payload = {"model_record_id": model.id, **patch}
    operation = "config.model.update"
    if entry == "http":
        from lamtools_core.app.http_agent_app import _register_model_operations
        from lamtools_core.app.operation_catalog import OperationCatalog

        catalog = OperationCatalog()
        _register_model_operations(catalog, work_root=None)
        operation = "config.models.upsert"
        payload.setdefault("model_id", model.model_id)
    result = asyncio.run(catalog.execute(operation, payload))
    assert result.status == "ok", result.payload
    assert json.loads(path.read_text(encoding="utf-8")) == {
        **{k: v for k, v in before.items() if k not in removed}, **expected,
    }
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize("operation", ["config.provider.create", "config.import_env"])
def test_preset_and_environment_import_respect_unreadable_files(config, monkeypatch, operation):
    old = config / "models" / "mycloud-fixture.jsonc"
    old.write_bytes(b"{broken")
    payload = {}
    if operation == "config.import_env":
        for name, value in {
            "PROVIDER_NAME": "mycloud", "MODEL_ID": "fixture", "BASE_URL": "https://fixture.test/v1",
            "API_KEY": "fixture", "API_TYPE": "openai",
        }.items():
            monkeypatch.setenv(f"LAMTOOLS_LLM_{name}", value)
    else:
        payload = {
            "name": "mycloud", "base_url": "https://fixture.test/v1", "api_key": "fixture",
            "models": [{"model_id": "fixture"}],
        }
    result = asyncio.run(build_config_operation_catalog().execute(operation, payload))
    assert result.status == "ok", result.payload
    assert old.read_bytes() == b"{broken"
    assert ModelStore().get_by_id("mycloud-fixture-2").model_id == "fixture"


def test_direct_write_keeps_explicit_id_updates_and_refuses_mismatches(config):
    store = ModelStore()
    model = ModelConfig(id="mycloud-fixture", model_id="fixture", display_name="old")
    path = store.write(model, scope="global", work_root=None)
    model.display_name = "new"
    store.write(model, scope="global", work_root=None)
    assert store.get_by_id(model.id).display_name == "new"
    original = b'{"id":"another-record","model_id":"other"}'
    path.write_bytes(original)
    with pytest.raises(ValueError):
        store.write(model, scope="global", work_root=None)
    assert path.read_bytes() == original


@pytest.fixture
def env_import(config, monkeypatch):
    for name, value in {
        "PROVIDER_NAME": "Fixture", "MODEL_ID": "daily", "BASE_URL": "https://fixture.test/v1/",
        "API_KEY": "new-fixture", "API_TYPE": "openai",
    }.items():
        monkeypatch.setenv(f"LAMTOOLS_LLM_{name}", value)
    project = str(config.parent / "project")
    return build_config_operation_catalog(work_root=project), project


@pytest.mark.parametrize("conflict", ["url", "type", "project", "project-only", "broken", "ambiguous"])
def test_environment_import_rejects_conflicting_targets(config, env_import, conflict):
    # user:“不要改别人要实现的功能”+(环境导入不向其他服务写密钥，也不把项目覆盖复制到全局。)
    catalog, project = env_import
    store = ProviderStore()
    if conflict == "broken":
        directory = config / "providers"
        directory.mkdir()
        (directory / "Fixture.jsonc").write_bytes(b"{broken")
    elif conflict != "project-only":
        store.write(ProviderConfig(
            id="fixture", name="Fixture", api_key="old-fixture",
            base_url="https://other.test/v1" if conflict == "url" else "https://fixture.test/v1",
            api_type="anthropic" if conflict == "type" else "openai",
        ), scope="global", work_root=None)
    if conflict in {"project", "project-only"}:
        store.write(ProviderConfig(
            id="fixture", name="Fixture", api_key="project-only", base_url="https://fixture.test/v1",
            notes="project notes",
        ), scope="project", work_root=project)
    if conflict == "ambiguous":
        store.write(ProviderConfig(id="other", name="Fixture", base_url="https://fixture.test/v1"),
                    scope="global", work_root=None)
    before = {path: path.read_bytes() for path in config.parent.rglob("*.jsonc")}
    result = asyncio.run(catalog.execute("config.import_env", {}))
    assert result.status == "error"
    assert "new-fixture" not in str(result.payload)
    assert {path: path.read_bytes() for path in config.parent.rglob("*.jsonc")} == before


def test_environment_import_reuses_same_service_and_preserves_settings(config, env_import):
    catalog, _ = env_import
    store = ProviderStore()
    path = store.write(ProviderConfig(id="fixture", name="Fixture", api_key="old-fixture",
                                     base_url="https://fixture.test/v1", notes="保持原设置"),
                       scope="global", work_root=None)
    before = json.loads(path.read_text(encoding="utf-8"))
    for _ in range(2):
        result = asyncio.run(catalog.execute("config.import_env", {}))
        assert result.status == "ok", result.payload
    assert json.loads(path.read_text(encoding="utf-8")) == {**before, "api_key": "new-fixture"}
    assert len(store.list_sync()) == 1
    assert len(ModelStore().list_sync()) == 1


@pytest.mark.parametrize("existing", [True, False])
def test_environment_import_does_not_replace_concurrent_provider(config, env_import, monkeypatch, existing):
    catalog, _ = env_import
    if existing:
        ProviderStore().write(
            ProviderConfig(id="Fixture", name="Fixture", base_url="https://fixture.test/v1"),
            scope="global", work_root=None,
        )
    write = ProviderStore.write
    target = config / "providers" / "Fixture.jsonc"
    replacement = b'{"id":"Fixture","name":"Fixture","base_url":"https://different.test/v1"}'

    def race(self, provider, **kwargs):
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(replacement)
        return write(self, provider, **kwargs)

    monkeypatch.setattr(ProviderStore, "write", race)
    result = asyncio.run(catalog.execute("config.import_env", {}))
    assert result.status == "error"
    assert target.read_bytes() == replacement
    assert not ModelStore().list_sync()
