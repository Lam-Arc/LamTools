"""Tests for settings.jsonc (two-level namespaced app settings)."""
from __future__ import annotations

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import pytest

from lamtools_core.config.settings_store import delete_setting, get_setting, set_setting


def test_get_missing_namespace_returns_none(isolated_config_root: Path) -> None:
    assert get_setting("core.imagegen") is None
    assert not (isolated_config_root / "settings.jsonc").exists()


def test_set_and_get_round_trip(isolated_config_root: Path) -> None:
    set_setting("core.imagegen", {"enabled": True, "min_turns": 5})
    assert get_setting("core.imagegen") == {"enabled": True, "min_turns": 5}


def test_set_preserves_other_groups(isolated_config_root: Path) -> None:
    set_setting("core.sampleGroup", {"enabled": True})
    set_setting("core.imagegen", {"enabled": False, "model": "gpt-5"})
    set_setting("lamtools.modelRouting", {"routes": {"core": {"model_id": "m1"}}})

    data = __import__("json").loads((isolated_config_root / "settings.jsonc").read_text(encoding="utf-8"))
    assert data["core"]["sampleGroup"] == {"enabled": True}
    assert data["core"]["imagegen"] == {"enabled": False, "model": "gpt-5"}
    assert data["lamtools"]["modelRouting"]["routes"]["core"]["model_id"] == "m1"


def test_set_overwrites_namespace_value(isolated_config_root: Path) -> None:
    set_setting("core.imagegen", {"enabled": True, "min_turns": 3})
    set_setting("core.imagegen", {"enabled": False})
    assert get_setting("core.imagegen") == {"enabled": False}


def test_delete_removes_namespace(isolated_config_root: Path) -> None:
    set_setting("core.imagegen", {"enabled": True})
    assert delete_setting("core.imagegen") is True
    assert get_setting("core.imagegen") is None
    assert delete_setting("core.imagegen") is False


def test_delete_removes_group_when_last_key(isolated_config_root: Path) -> None:
    set_setting("core.imagegen", {"enabled": True})
    delete_setting("core.imagegen")
    data = __import__("json").loads((isolated_config_root / "settings.jsonc").read_text(encoding="utf-8"))
    assert "core" not in data or "imagegen" not in data["core"]


def test_jsonc_comments_and_trailing_commas_are_tolerated(isolated_config_root: Path) -> None:
    path = isolated_config_root / "settings.jsonc"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '{\n'
        '  "core": {\n'
        '    "imagegen": { "enabled": true, }, // trailing comma + comment\n'
        '  },\n'
        '}\n',
        encoding="utf-8",
    )
    assert get_setting("core.imagegen") == {"enabled": True}


@pytest.mark.parametrize("content", ["{ broken", "[]"])
def test_set_preserves_malformed_settings_before_recovery(
    isolated_config_root: Path,
    content: str,
) -> None:
    path = isolated_config_root / "settings.jsonc"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")

    set_setting("core.imagegen", {"enabled": True})

    backups = list(path.parent.glob("settings.jsonc.corrupt-*.bak"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == content
    assert get_setting("core.imagegen") == {"enabled": True}


def test_concurrent_updates_preserve_every_namespace(isolated_config_root: Path) -> None:
    def write(index: int) -> None:
        set_setting(f"concurrent.value_{index}", index)

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(write, range(40)))

    assert get_setting("concurrent") == {f"value_{index}": index for index in range(40)}


def test_failed_corrupt_backup_blocks_overwrite(
    isolated_config_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = isolated_config_root / "settings.jsonc"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{ broken", encoding="utf-8")

    def fail_rename(self: Path, target: Path) -> Path:
        raise PermissionError("backup denied")

    monkeypatch.setattr(Path, "rename", fail_rename)
    with pytest.raises(PermissionError, match="backup denied"):
        set_setting("core.imagegen", {"enabled": True})
    assert path.read_text(encoding="utf-8") == "{ broken"


@pytest.mark.parametrize("namespace", ["", ".key", "   "])
def test_empty_namespace_group_is_rejected(isolated_config_root: Path, namespace: str) -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        set_setting(namespace, True)
    assert not (isolated_config_root / "settings.jsonc").exists()


@pytest.mark.asyncio
async def test_realtime_settings_rpc_round_trip_and_validation(isolated_config_root: Path) -> None:
    from lamtools_core.config.operations import build_config_operation_catalog
    from lamtools_core.config.realtime_preferences import REALTIME_NAMESPACE, realtime_constraints

    catalog = build_config_operation_catalog()
    set_setting(REALTIME_NAMESPACE, {"future_option": True})
    content = "Keep replies concise.\nUse short examples."
    payload = {"namespace": REALTIME_NAMESPACE, "value": {"constraints": content}}
    saved = await catalog.execute("settings.update", payload)
    assert saved.status == "ok"
    assert saved.payload["value"] == {"future_option": True, "constraints": content}
    loaded = await catalog.execute("settings.get", {"namespace": REALTIME_NAMESPACE})
    assert loaded.payload == saved.payload
    assert realtime_constraints() == content

    for invalid in ({"constraints": "x" * 2001}, {"constraints": "a\x00b"}, {"constraints": "", "unknown": True}):
        rejected = await catalog.execute("settings.update", {"namespace": REALTIME_NAMESPACE, "value": invalid})
        assert rejected.status == "error"
    assert realtime_constraints() == content
    assert (await catalog.execute("settings.update", {"namespace": REALTIME_NAMESPACE, "value": {"constraints": ""}})).status == "ok"
    assert realtime_constraints() == ""


@pytest.mark.asyncio
async def test_realtime_subtitle_backdrop_persists_and_does_not_replace_rules(isolated_config_root: Path) -> None:
    from lamtools_core.config.operations import build_config_operation_catalog
    from lamtools_core.config.realtime_preferences import REALTIME_NAMESPACE, realtime_subtitle_backdrop

    def payload(value: dict) -> dict:
        return {"namespace": REALTIME_NAMESPACE, "value": value}

    assert realtime_subtitle_backdrop() is False
    catalog = build_config_operation_catalog()
    assert (await catalog.execute("settings.update", payload({"constraints": "Keep this"}))).status == "ok"
    assert (await catalog.execute("settings.update", payload({"subtitle_backdrop": True}))).status == "ok"
    assert realtime_subtitle_backdrop() is True
    reopened = build_config_operation_catalog()
    value = (await reopened.execute("settings.get", {"namespace": REALTIME_NAMESPACE})).payload["value"]
    assert value == {"constraints": "Keep this", "subtitle_backdrop": True}
    for invalid in ("true", 1, None):
        assert (await reopened.execute("settings.update", payload({"subtitle_backdrop": invalid}))).status == "error"
    assert (await reopened.execute("settings.update", payload({"constraints": "Still here"}))).status == "ok"
    assert realtime_subtitle_backdrop() is True
    assert (await reopened.execute("settings.update", payload({"subtitle_backdrop": False}))).status == "ok"
    assert realtime_subtitle_backdrop() is False
    assert get_setting(REALTIME_NAMESPACE) == {"constraints": "Still here", "subtitle_backdrop": False}
