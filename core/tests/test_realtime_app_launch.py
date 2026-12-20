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
async def test_no_native_launch_after_takeover_and_no_success_for_invisible(monkeypatch):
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
    assert await desk.launch_app_verified("画图", lambda: True) == ("cancelled", "")
    assert events == ["lookup"]


func_mock_rect = (0, 0, 1920, 1080)


def mock_desktop(monkeypatch):
    desk = d.NativeDesktop(func_mock_rect)
    app = apps.InstalledApp("画图", aumid="PaintCorp_abcdefghijklm!App")
    events = []
    desk._require_owner = lambda: SimpleNamespace(user_took_over=lambda: False)
    monkeypatch.setattr(d, "_contains_display", lambda bounds: True)
    monkeypatch.setattr(d.win32, "foreground_window", lambda: 11)
    monkeypatch.setattr(d, "_has_foreground_on", lambda bounds, hwnd: None)
    monkeypatch.setattr(d.win32, "last_input_tick", lambda: 100)
    monkeypatch.setattr(apps, "resolve", lambda name: events.append("lookup") or apps.Resolution("unique", app))
    monkeypatch.setattr(apps, "launch", lambda answer: events.append("launch"))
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
