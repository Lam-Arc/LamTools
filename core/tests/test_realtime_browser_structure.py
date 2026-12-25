
from dataclasses import replace
import time
from types import SimpleNamespace

import pytest

from lamtools_core.local_models import realtime_desktop as desktop


def node(ref, role, name, identity=None, **kwargs):
    return dict(ref=ref, role=role, name=name, browser_identity=identity, bounds=[54, 90, 100, 30],
                enabled=True, **kwargs)


def test_browser_snapshot_excludes_chrome_duplicates_and_unusable_controls():
    controls = desktop.browser_controls([
        node("e1", "Edit", "Address and search bar"),
        node("e2", "Edit", "Search products", [11, 123]),
        node("e3", "Edit", "Search hidden", [11, 124], offscreen=True),
        node("e4", "Edit", "Search password", [11, 125], secure=True),
        node("e5", "Button", "Search", [11, 126]),
        node("e6", "Button", " SEARCH ", [11, 127]),
        node("e7", "Button", "Next page", [11, 128]),
    ], (0, 0, 600, 420))
    assert [(c.ref, c.role, c.name) for c in controls] == [
        ("b2", "Edit", "Search products"), ("b7", "Button", "Next page"),
    ]


def test_ref_kind_validation_and_coordinate_fallback_are_independent():
    view = desktop.View("image", 600, 420, 10, "Test", b"frame", 50,
                        browser_controls=(desktop.BrowserControl("b2", "Edit", "Search products", (11, 123)),
                                          desktop.BrowserControl("b7", "Button", "Next page", (11, 128))),
                        browser_snapshot=4)
    def parse(**step):
        return desktop.validate_step(step, view, allow_submit=True)
    assert parse(action="type_and_submit", ref="b2", text="mathematics")
    assert not parse(action="type_and_submit", ref="b7", text="mathematics")
    assert not parse(action="click", ref="b2")
    assert parse(action="click", ref="b7")
    assert not parse(action="click", ref="b99")
    assert parse(action="click", x=51, y=121)
    assert parse(action="type_and_submit", text="mathematics")


@pytest.mark.asyncio
@pytest.mark.parametrize("situation,operations,reason", [
    ("ok", ["focus", "literal", "enter"], None),
    ("old_value", ["focus", "select", "literal", "enter"], None),
    ("already", ["focus", "enter"], None),
    ("overlay", [], "point_occluded"),
    ("stale", [], "browser_ref_stale"),
    ("changed_focus", ["focus"], "focus_changed"),
    ("replaced_after_write", ["focus", "literal"], "focus_changed"),
    ("foreground_changed", [], "browser_ref_stale"),
])
async def test_guarded_browser_submission(monkeypatch, situation, operations, reason):
    native = desktop.NativeDesktop((0, 0, 600, 420))
    view = desktop.View("image", 600, 420, 10, "Browser", b"frame", 50,
                        browser_controls=(desktop.BrowserControl("b2", "Edit", "Search products", (11, 123)),),
                        browser_snapshot=4, uia_window_ref="generation1")
    sample = desktop.screen.Sample(1, time.monotonic(), 0, desktop.screen.Display("TEST", native.bounds),
                                   1.0, 600, 420, "image", b"frame", None, "", False)
    view = replace(view, sample=sample)
    calls = []
    tick = 50
    field = "match" if situation == "already" else ("other" if situation == "old_value" else "empty")
    def effect(name):
        nonlocal tick
        calls.append(name)
        tick += 1
    def check_ref(hwnd, snapshot, ref, role, identity, *, search):
        assert (hwnd, snapshot, ref, role, identity, search) == (
            10, 4, "e2", "Edit", (11, 123), True)
        return None if situation in ("stale", "foreground_changed") else (70, 80)
    def read_focus(hwnd, text, *, search_only):
        assert (hwnd, text, search_only) == (10, "mathematics", True)
        if situation == "changed_focus" or (situation == "replaced_after_write" and "literal" in calls):
            return ((11, 777), field, "search")
        return ((11, 123), field, "search")
    def type_literal(text):
        nonlocal field
        assert text == "mathematics"
        effect("literal")
        field = "match"
    owner = SimpleNamespace(guard=lambda verb: None, user_took_over=lambda: False,
                            mark_injected=lambda: None, run_input=lambda _, effect, **__: effect(),
                            windows=SimpleNamespace(resolve=lambda ref: 10))
    monkeypatch.setattr(native, "_require_owner", lambda: owner)
    monkeypatch.setattr(native, "_view_info", lambda *_, **kw: SimpleNamespace(class_name="Chrome_WidgetWin_1"))
    monkeypatch.setattr(desktop, "shared_helper", lambda: SimpleNamespace(browser_ref_point=check_ref,
                                                                          focused_web_edit=read_focus))
    monkeypatch.setattr(desktop.win32, "window_from_point", lambda x, y: 46 if situation == "overlay" else 10)
    monkeypatch.setattr(desktop.win32, "root_window", lambda w: w)
    monkeypatch.setattr(desktop.win32, "last_input_tick", lambda: tick)
    monkeypatch.setattr(desktop.win32, "mouse_click", lambda x, y: effect("focus"))
    monkeypatch.setattr(desktop.win32, "type_text", type_literal)
    monkeypatch.setattr(desktop.win32, "press_keys", lambda keys: effect("select" if keys == ["ctrl", "a"] else keys[0]))
    step = {"action": "type_and_submit", "ref": "b2", "text": "mathematics",
            "_live": lambda: True, "_submission_key": ("tool", "frame")}
    if reason:
        with pytest.raises((desktop.DesktopStopped, desktop.DesktopPointOccluded)) as failure:
            await native.act(view, step)
        assert failure.value.reason == reason
    else:
        assert "same verified focused edit" in await native.act(view, step)
        with pytest.raises(desktop.DesktopStopped, match="already started"):
            await native.act(replace(view, input_tick=tick), step)
    assert calls == operations



@pytest.mark.asyncio
async def test_button_ref_in_a_different_window_never_retargets(monkeypatch):
    native = desktop.NativeDesktop((0, 0, 600, 420))
    control = desktop.BrowserControl("b7", "Button", "Next page", (11, 128))
    view = desktop.View("image", 600, 420, 10, "Browser", b"frame", 50,
                        browser_controls=(control,), browser_snapshot=19, uia_window_ref="generation1")
    sample = desktop.screen.Sample(1, time.monotonic(), 0, desktop.screen.Display("TEST", native.bounds),
                                   1.0, 600, 420, "image", b"frame", None, "", False)
    view = replace(view, sample=sample)
    calls = []
    active = SimpleNamespace(guard=lambda _: None, run_input=lambda _, f, **__: f(),
                             windows=SimpleNamespace(resolve=lambda ref: 10),
                             user_took_over=lambda: False, mark_injected=lambda: None)
    monkeypatch.setattr(native, "_require_owner", lambda: active)
    monkeypatch.setattr(native, "_view_info", lambda *_, **kw: SimpleNamespace(class_name="Chrome_WidgetWin_1"))
    monkeypatch.setattr(desktop.win32, "last_input_tick", lambda: 50)
    monkeypatch.setattr(desktop.win32, "window_from_point", lambda x, y: 10)
    monkeypatch.setattr(desktop.win32, "root_window", lambda window: window)
    monkeypatch.setattr(desktop.win32, "mouse_click", lambda x, y: calls.append((x, y)))
    live_hwnd = 11
    def lookup(hwnd, snapshot, ref, role, identity, *, search):
        assert (snapshot, ref, role, identity, search) == (19, "e7", "Button", (11, 128), False)
        return (55, 69) if hwnd == live_hwnd else None
    monkeypatch.setattr(desktop, "shared_helper", lambda: SimpleNamespace(browser_ref_point=lookup))
    step = {"action": "click", "ref": "b7", "_live": lambda: True}
    with pytest.raises(desktop.DesktopStopped, match="control changed"):
        await native.act(view, step)
    assert calls == []
    live_hwnd = 10
    assert "verified browser control" in await native.act(view, step)
    assert calls == [(55, 69)]


def test_native_browser_snapshot_does_not_offer_unguarded_aliases(monkeypatch):
    controls = [node("e2", "Edit", "Search products", [11, 123]),
                node("e5", "Button", "Search", [11, 126]),
                node("e6", "Button", "Search", [11, 127]),
                node("e10", "Button", "Other", [11, 130]),
                node("e11", "Button", "Toolbar")]
    helper = SimpleNamespace(tree=lambda *_a, **_k: {"snapshot": 3, "nodes": controls})
    monkeypatch.setattr(desktop, "shared_helper", lambda: helper)
    info = SimpleNamespace(hwnd=10, title="Browser", class_name="Chrome_WidgetWin_1")
    native = desktop.NativeDesktop((0, 0, 600, 420))
    aliases, _, _, refs, snapshot = native._accessibility(info)
    assert snapshot == 3
    assert aliases == (("e11", "Toolbar"),)
    assert [(c.ref, c.name) for c in refs] == [("b2", "Search products"), ("b10", "Other")]
