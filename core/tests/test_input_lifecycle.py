import threading
import time

import pytest

from lamtools_core.computer_use import input_lifecycle as life, session, win32

def held(code, release, route="window_message"):
    return life.Held(route, "key", code, 10, 11, release)

def test_ledger_clean_reverse_and_retain_failed():
    seen = []
    ledger = life.Ledger()
    def failed():
        seen.append(2)
        raise RuntimeError("up failed")
    ledger.acquire(held(1, lambda: seen.append(1)), lambda: None)
    ledger.acquire(held(2, failed), lambda: None)
    ledger.acquire(held(3, lambda: seen.append(3)), lambda: None)
    result = ledger.release_all()
    assert seen == [3, 2, 1]
    assert [r["delivery"] for r in result] == ["queued", "failed", "queued"]
    assert ledger.snapshot()[0]["code"] == 2
    with pytest.raises(life.InputLifecycleError):
        ledger.release("window_message", "key", 1)

def test_only_successful_down_owned():
    ledger = life.Ledger()
    def failed():
        raise RuntimeError("SendInput sent 0/1")
    with pytest.raises(RuntimeError):
        ledger.acquire(held(1, lambda: pytest.fail("unowned")), failed)
    assert ledger.release_all() == []

def test_prior_explicit_hold_survives_combo():
    ledger = life.Ledger()
    seen = []
    ledger.acquire(held(1, lambda: seen.append(1)), lambda: None)
    with life.action_scope(ledger):
        with life.temporary() as tmp:
            tmp.acquire(held(2, lambda: seen.append(2)), lambda: None)
    assert seen == [2]
    assert ledger.snapshot()[0]["code"] == 1

def test_preexisting_physical_modifier_never_released(monkeypatch):
    seen = []
    monkeypatch.setattr(win32, "_physical_down", lambda key: key == 0x11)
    monkeypatch.setattr(win32, "_send_vk", lambda vk, flags: seen.append((vk, flags)))
    win32.press_keys(["ctrl", "a"])
    assert seen == [(0x41, 0), (0x41, win32.KEYEVENTF_KEYUP)]

def test_modifier_down_failure_releases_successful_prefix(monkeypatch):
    seen = []
    monkeypatch.setattr(win32, "_physical_down", lambda key: False)
    def inject(vk, flags):
        seen.append((vk, flags))
        if vk == 0x10 and flags == 0:
            raise win32.Win32Error("0/1")
    monkeypatch.setattr(win32, "_send_vk", inject)
    with pytest.raises(win32.Win32Error):
        win32.press_keys(["ctrl", "shift", "a"])
    assert seen == [(0x11, 0), (0x10, 0), (0x11, win32.KEYEVENTF_KEYUP)]

def test_cancellation_releases_drag_button(monkeypatch):
    seen = []
    monkeypatch.setattr(win32, "_physical_down", lambda key: False)
    monkeypatch.setattr(win32, "move_mouse", lambda *point: seen.append(point))
    monkeypatch.setattr(win32, "_send_inputs", lambda events: seen.extend(events))
    ledger = life.Ledger()
    with life.action_scope(ledger, lambda: len(seen) >= 2):
        with pytest.raises(life.InputLifecycleError):
            win32.mouse_drag(0, 0, 10, 10)
    assert seen[-1][-1] == win32.MOUSEEVENTF_LEFTUP
    assert ledger.snapshot() == []

def test_stop_cleans_explicit_hold_without_other_owner():
    a = session.Session("a","a")
    b = session.Session("b","b")
    seen = []
    a.held_inputs.acquire(held(1, lambda: seen.append("a")), lambda: None)
    b.held_inputs.acquire(held(1, lambda: seen.append("b")), lambda: None)
    a.stop()
    assert seen == ["a"]
    assert a.state == "stopped"
    assert b.held_inputs.snapshot()
    b.release_held_inputs()
    assert seen == ["a","b"]

def test_stop_during_sleep_releases_and_drains():
    a = session.Session("a","a")
    ready = threading.Event()
    seen = []
    def dispatch():
        a.held_inputs.acquire(held(1, lambda: seen.append("up")), lambda: None)
        ready.set()
        life.cancellable_sleep(10)
    def run():
        with pytest.raises(life.InputLifecycleError):
            a.run_input("drag", dispatch)
    worker = threading.Thread(target=run)
    worker.start()
    assert ready.wait(2)
    a.stop()
    worker.join(2)
    assert not worker.is_alive()
    assert a.state == "stopped"
    assert seen == ["up"]

@pytest.mark.asyncio
async def test_failed_cleanup_owner_can_retry_but_cannot_be_replaced(tmp_path):
    from lamtools_core.computer_use import tools
    from lamtools_core.tool import ToolCall
    a = session.start("owner unresolved")
    attempts = []
    def release():
        attempts.append(True)
        if len(attempts) == 1:
            raise RuntimeError("first up not queued")
    try:
        a.held_inputs.acquire(held(1, release), lambda: None)
        a.stop()
        assert a.held_inputs.snapshot()
        with pytest.raises(session.GuardError, match="unresolved"):
            session.start("other")
        call = ToolCall(id="test", name="computer_use", arguments={"action":"release_all"})
        result = await tools.handle(call, work_root=tmp_path)
        assert result.status == "ok"
        assert not a.held_inputs.snapshot()
        assert session.start("other").task_id != a.task_id
    finally:
        session.clear()


def test_target_gone_receipt_retires_without_claiming_up():
    a = life.Ledger()
    a.acquire(held(1, lambda: "target_gone"), lambda: None)
    result = a.release_all()
    assert result[0]["delivery"] == "target_gone"
    assert a.snapshot() == []
