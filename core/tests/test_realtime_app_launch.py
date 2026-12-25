import asyncio
from types import SimpleNamespace

import pytest

from lamtools_core.computer_use import installed_apps as apps
from lamtools_core.local_models import realtime_desktop as d


def test_lookup_is_exact_deduplicates_identity_not_display_name(monkeypatch):
    one = apps.InstalledApp("画图", aumid="PaintCorp_abcdefghijklm!App")
    copy = apps.InstalledApp("画图", aumid="paintcorp_abcdefghijklm!app")
    two = apps.InstalledApp("画图", aumid="OtherPaint_abcdefghijklm!App")
    near = apps.InstalledApp("画图查看器", aumid="ViewerCorp_abcdefghijklm!App")
    monkeypatch.setattr(apps, "_catalog", lambda name: iter((one, copy, near)))
    assert apps.resolve("画图").app == one
    assert apps.resolve("画").status == "missing"
    monkeypatch.setattr(apps, "_catalog", lambda name: iter((one, copy, two)))
    assert apps.resolve("画图").status == "ambiguous"


@pytest.mark.asyncio
async def test_native_dispatch_then_two_visible_receipts_even_with_valid_launch(monkeypatch):
    desk, app, events = mock_desktop(monkeypatch)
    # Match once only if the same window is painted in two distinct samples.
    observed = iter([None, None, (8, 5), (8, 5), (8, 6)])
    async def painted(app, **_):
        events.append("check")
        return next(observed)
    desk._existing_painted_app = painted
    assert await desk.launch_app_verified("画图", lambda: True) == ("verified", "已打开「画图」。")
    assert events == ["lookup", "check", "launch", "check", "check", "check", "check"]


@pytest.mark.asyncio
async def test_mouse_input_does_not_cancel_app_launch_but_explicit_stop_does(monkeypatch):
    desk, app, events = mock_desktop(monkeypatch)
    monkeypatch.setattr(d, "_APP_VISIBLE_DEADLINE", 0.0)
    desk._visible_app_window = lambda a: 0
    assert (await desk.launch_app_verified("画图", lambda: True))[0] == "pending"
    assert events == ["lookup", "launch"]
    events.clear()
    old = apps.resolve
    def takeover(name):
        answer = old(name)
        monkeypatch.setattr(d.win32, "last_input_tick", lambda: 101)
        return answer
    monkeypatch.setattr(apps, "resolve", takeover)
    assert (await desk.launch_app_verified("画图", lambda: True))[0] == "pending"
    assert events == ["lookup", "launch"]
    events.clear()
    sharing = [True]
    def revoke(name):
        answer = old(name)
        sharing[0] = False
        return answer
    monkeypatch.setattr(apps, "resolve", revoke)
    assert await desk.launch_app_verified("画图", lambda: sharing[0]) == ("cancelled", "")
    assert events == ["lookup"]


func_mock_rect = (0, 0, 1920, 1080)


def mock_desktop(monkeypatch):
    desk = d.NativeDesktop(func_mock_rect)
    app = apps.InstalledApp("画图", aumid="PaintCorp_abcdefghijklm!App")
    events = []
    desk._require_owner = lambda: SimpleNamespace(user_took_over=lambda: False)
    desk._visible_app_window = lambda a: 0
    monkeypatch.setattr(d, "_contains_display", lambda bounds: True)
    monkeypatch.setattr(d.win32, "foreground_window", lambda: 11)
    monkeypatch.setattr(d, "_has_foreground_on", lambda bounds, hwnd: None)
    monkeypatch.setattr(d.win32, "last_input_tick", lambda: 100)
    monkeypatch.setattr(apps, "resolve", lambda name: events.append("lookup") or apps.Resolution("unique", app))
    monkeypatch.setattr(apps, "launch", lambda answer: events.append("launch"))
    monkeypatch.setattr(d.win32, "list_windows", lambda: [])
    return desk, app, events


@pytest.mark.asyncio
async def test_missing_or_ambiguous_app_has_no_action(monkeypatch):
    desk, app, events = mock_desktop(monkeypatch)
    for status in ("missing", "ambiguous"):
        monkeypatch.setattr(apps, "resolve", lambda name: apps.Resolution(status))
        assert (await desk.launch_app_verified("画图", lambda: True))[0] == "unverified"
    assert events == []

@pytest.mark.asyncio
async def test_already_visible_app_is_not_relaunched(monkeypatch):
    desk, app, events = mock_desktop(monkeypatch)
    async def already_open(app):
        return 123, 3
    desk._existing_painted_app = already_open
    assert await desk.launch_app_verified("画图", lambda: True) == ("verified", "已经打开「画图」。")
    assert events == ["lookup"]


def test_windows_launcher_does_not_accept_shells_scripts_or_raw_paths(monkeypatch):
    assert not apps._package_allowed("Microsoft.WindowsTerminal_8wekyb3d8bbwe!App")
    for target in (r"C:\Windows\System32\cmd.exe", r"C:\setup.ps1", r"\\server\share\app.exe",
                   r"C:relative.exe", r"C:\Windows\..\unexpected.exe"):
        assert not apps._local_exe(target)
    monkeypatch.setattr(apps, "_catalog", lambda _: pytest.fail("Path lookup crossed the catalog boundary"))
    assert apps.resolve(r"C:\Windows\System32\calc.exe").status == "missing"


def test_installed_catalog_label_can_include_punctuation_without_becoming_path_or_arguments(monkeypatch):
    entry = apps.InstalledApp("Paint: Workshop", aumid="PaintCorp_abcdefghijklm!App")
    monkeypatch.setattr(apps, "_catalog", lambda name: iter((entry,)))
    assert apps.resolve("Paint: Workshop").app == entry
    assert apps.resolve("Paint: Workshop --some-argument").status == "missing"


def test_registered_start_menu_source_annotations_are_ignored_not_executed():
    assert apps._is_start_menu_annotation("--scene=startmenu")
    assert apps._is_start_menu_annotation("--source-shortcut-location=start-menu")
    assert apps._is_start_menu_annotation("")
    for arg in ("--app-id=abc", "--scene=startmenu --other", "file.txt", "-Command something"):
        assert not apps._is_start_menu_annotation(arg)


@pytest.mark.asyncio
@pytest.mark.parametrize("minimized", [False, True])
async def test_launch_reuses_existing_background_or_minimized_window(monkeypatch, minimized):
    desk, app, events = mock_desktop(monkeypatch)
    def row(hwnd, pid, minimized=False):
        return d.win32.WindowInfo(hwnd=hwnd, title="App", class_name="AppWindow", pid=pid,
                                  x=50, y=50, width=800, height=600, z=0,
                                  minimized=minimized, elevated=False)
    monkeypatch.setattr(d.win32, "list_windows", lambda: [row(21, 71), row(22, 72, minimized)])
    monkeypatch.setattr(d.win32, "window_monitor_bounds", lambda hwnd: func_mock_rect)
    monkeypatch.setattr(apps, "window_matches", lambda a, hwnd, pid: pid == 72)
    async def focus(choice, live):
        events.append(("focus", choice.hwnd, choice.minimized))
        return "verified", "raised"
    desk.focus_existing = focus
    assert (await desk.launch_app_verified(app.label, lambda: True))[0] == "verified"
    assert events == ["lookup", ("focus", 22, minimized)]


@pytest.mark.asyncio
async def test_existing_window_focus_failure_never_launches_duplicate(monkeypatch):
    desk, app, events = mock_desktop(monkeypatch)
    row = d.win32.WindowInfo(hwnd=22, title="App", class_name="AppWindow", pid=72,
                              x=50, y=50, width=800, height=600, z=0,
                              minimized=False, elevated=False)
    monkeypatch.setattr(d.win32, "list_windows", lambda: [row])
    monkeypatch.setattr(apps, "window_matches", lambda a, hwnd, pid: True)
    async def focus(choice, live):
        events.append("focus")
        return None
    desk.focus_existing = focus
    assert (await desk.launch_app_verified(app.label, lambda: True))[0] == "pending"
    assert events == ["lookup", "focus"]


@pytest.mark.asyncio
async def test_existing_window_off_shared_display_never_launches_duplicate(monkeypatch):
    desk, app, events = mock_desktop(monkeypatch)
    row = d.win32.WindowInfo(hwnd=22, title="App", class_name="AppWindow", pid=72,
                              x=2200, y=50, width=800, height=600, z=0,
                              minimized=False, elevated=False)
    monkeypatch.setattr(d.win32, "list_windows", lambda: [row])
    monkeypatch.setattr(apps, "window_matches", lambda a, hwnd, pid: True)
    assert (await desk.launch_app_verified(app.label, lambda: True))[0] == "unverified"
    assert events == ["lookup"]
