"""Tests for 设置 → 通用 → 保持电脑运行 (keep-awake)."""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from lamtools_core.config.settings_store import set_setting
from lamtools_core.runtime import power


@pytest.fixture()
def fake_execution_state(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Capture SetThreadExecutionState flags instead of touching the real machine."""
    calls: list[int] = []

    def _fake(flags: int) -> int:
        calls.append(flags)
        return 1

    monkeypatch.setattr(power, "_set_execution_state", _fake)
    monkeypatch.setattr(power, "platform_supported", lambda: True)
    monkeypatch.setattr(power, "_applied", False)
    return calls


def test_defaults_to_off(isolated_config_root: Path) -> None:
    assert power.keep_awake_enabled() is False
    assert power.is_applied() is False


def test_enabling_holds_the_machine_awake(isolated_config_root: Path, fake_execution_state: list[int]) -> None:
    set_setting(power.KEEP_AWAKE_NAMESPACE, {"enabled": True})

    assert power.apply_keep_awake() is True
    assert power.is_applied() is True
    # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
    assert fake_execution_state[-1] == 0x80000001


def test_disabling_releases_the_request(isolated_config_root: Path, fake_execution_state: list[int]) -> None:
    set_setting(power.KEEP_AWAKE_NAMESPACE, {"enabled": True})
    power.apply_keep_awake()

    set_setting(power.KEEP_AWAKE_NAMESPACE, {"enabled": False})
    assert power.apply_keep_awake() is False
    assert power.is_applied() is False
    # ES_CONTINUOUS alone clears the system-required request.
    assert fake_execution_state[-1] == 0x80000000


def test_unsupported_platform_reports_inactive(isolated_config_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(power, "platform_supported", lambda: False)
    monkeypatch.setattr(power, "_set_execution_state", lambda flags: None)
    monkeypatch.setattr(power, "_applied", False)
    set_setting(power.KEEP_AWAKE_NAMESPACE, {"enabled": True})

    assert power.apply_keep_awake() is False
    status = power.keep_awake_status()
    assert status == {"enabled": True, "applied": False, "supported": False}


def test_os_refusal_is_not_reported_as_applied(
    isolated_config_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(power, "platform_supported", lambda: True)
    monkeypatch.setattr(power, "_set_execution_state", lambda flags: 0)
    monkeypatch.setattr(power, "_applied", False)
    set_setting(power.KEEP_AWAKE_NAMESPACE, {"enabled": True})

    assert power.apply_keep_awake() is False


def test_merge_keep_awake_validates_the_flag(isolated_config_root: Path) -> None:
    assert power.merge_keep_awake({}, {"enabled": True}) == {"enabled": True}
    assert power.merge_keep_awake({"enabled": True}, {}) == {"enabled": True}
    assert power.merge_keep_awake({}, {"enabled": "yes"}) is None
    assert power.merge_keep_awake({}, {"unknown": 1}) == {"enabled": False}


@pytest.mark.asyncio
async def test_settings_rpc_applies_the_switch_immediately(
    isolated_config_root: Path, fake_execution_state: list[int]
) -> None:
    from lamtools_core.config.operations import build_config_operation_catalog

    catalog = build_config_operation_catalog()

    turned_on = await catalog.execute(
        "settings.update", {"namespace": "core.keepAwake", "value": {"enabled": True}}, metadata={}
    )
    assert turned_on.status == "ok"
    assert power.is_applied() is True

    rejected = await catalog.execute(
        "settings.update", {"namespace": "core.keepAwake", "value": {"enabled": "yes"}}, metadata={}
    )
    assert rejected.status == "error"
    # The rejected write must not flip the machine back off.
    assert power.keep_awake_enabled() is True
    assert power.is_applied() is True

    turned_off = await catalog.execute(
        "settings.update", {"namespace": "core.keepAwake", "value": {"enabled": False}}, metadata={}
    )
    assert turned_off.status == "ok"
    assert power.is_applied() is False

@pytest.fixture()
def display_events(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    events: list[str] = []

    def acquire():
        events.append("on")
        return lambda: events.append("off")

    monkeypatch.setattr(power, "_request_work_display", acquire)
    return events


@pytest.mark.asyncio
async def test_work_display_tracks_only_live_work_until_last_owner_finishes(display_events: list[str]) -> None:
    from lamtools_core.runtime import RuntimeTaskRegistry

    display = power.WorkDisplay()
    registry = RuntimeTaskRegistry(track_work=display.track_task)
    assert registry.accept_run("claim-only", "not-running")
    assert not display_events

    finishing = asyncio.Event()
    done = asyncio.create_task(finishing.wait())
    other = asyncio.create_task(asyncio.Event().wait())
    assert registry.register("first", done, run_id="first1")
    assert registry.register("first", done, run_id="first1")
    assert registry.register("other", other, run_id="other1")
    assert display_events == ["on"]
    finishing.set()
    await done
    assert display_events == ["on"]

    registry.cancel("other", run_id="other1", force=True)
    await asyncio.gather(other, return_exceptions=True)
    assert display_events == ["on", "off"]
    await registry.shutdown()
    display.close()
    assert display_events == ["on", "off"]


@pytest.mark.asyncio
async def test_display_setting_changes_immediately_during_work_without_system_sleep_side_effect(
    display_events: list[str], fake_execution_state: list[int],
) -> None:
    from lamtools_core.config.operations import build_config_operation_catalog

    display = power.WorkDisplay()
    catalog = build_config_operation_catalog(set_work_display=display.set_enabled)
    release = display.hold()
    for value, expected in [(False, ["on", "off"]), ("yes", ["on", "off"]), (True, ["on", "off", "on"])]:
        outcome = await catalog.execute(
            "settings.update", {"namespace": power.KEEP_AWAKE_NAMESPACE, "value": {"display_while_working": value}},
        )
        assert outcome.status == ("error" if value == "yes" else "ok")
        assert display_events == expected
    assert fake_execution_state == []

    display.close()
    release()
    display.hold()()
    assert display_events == ["on", "off", "on", "off"]


@pytest.mark.asyncio
async def test_realtime_holds_display_after_start_and_releases_on_stop_or_failure(display_events: list[str]) -> None:
    from lamtools_core.local_models.realtime import Realtime

    display = power.WorkDisplay()
    fail = asyncio.Event()

    async def run():
        await fail.wait()
        raise ValueError("renderer gone")

    service = Realtime(SimpleNamespace(), main_agent_factory=lambda *args: SimpleNamespace(run=run))
    service.endpoint = lambda: SimpleNamespace()
    service.hold_display = display.hold
    id_ = "a" * 32
    assert not display_events
    await service.dispatch({"id": id_, "action": "start"})
    await service.dispatch({"id": id_, "action": "start"})
    assert display_events == ["on"]
    await service.dispatch({"id": id_, "action": "stop"})
    assert display_events == ["on", "off"]

    await service.dispatch({"id": id_, "action": "start"})
    assert display_events == ["on", "off", "on"]
    active = service.session
    assert active is not None and active.task is not None
    fail.set()
    assert isinstance((await asyncio.gather(active.task, return_exceptions=True))[0], ValueError)
    assert display_events == ["on", "off", "on", "off"]
    await service.close()
    display.close()
