import asyncio
import json
from types import SimpleNamespace

import pytest

from lamtools_core.computer_use import installed_apps as apps
from lamtools_core.local_models import realtime_desktop as d


def app_line(evidence, **extra):
    return "APP " + json.dumps({"evidence": evidence, **extra}, ensure_ascii=False)


@pytest.mark.parametrize(("speech", "name"), [
    ("请启动系统的计算器应用", "计算器"),
    ("打开记事本", "记事本"),
    ("先打开画图", "画图"),
    ("please open the Calculator app", "Calculator"),
    ("launch Microsoft Edge", "Microsoft Edge"),
])
def test_explicit_launch_uses_the_quoted_spoken_name(speech, name):
    turn = d.parse_app_turn(app_line(speech), speech + "，保持原设置。")
    assert turn is not None and turn.operation == "launch_app"
    assert turn.app_name == name


@pytest.mark.parametrize("speech", [
    "不要打开画图", "比如打开画图", "如何打开画图", "切换到计算器", "打开",
    "请用浏览器打开哔哩哔哩官网", "打开文件中的画图", "打开 C:\\Windows\\calc.exe",
    "打开 https://a.org", "打开画图 /foo", "打开画图然后卸载", "打开画图安装包",
])
def test_launch_disallows_unrelated_or_argument_bearing_requests(speech):
    assert d.parse_app_turn(app_line(speech), speech) is None


def test_no_invented_name_negative_context_or_extra_payload():
    assert d.parse_app_turn(app_line("打开画图", path="C:\\Paint.exe"), "打开画图") is None
    assert d.parse_app_turn(app_line("打开画图"), "打开记事本") is None
    assert d.parse_app_turn(app_line("打开画图"), "不要打开画图") is None
    assert d.parse_app_turn(app_line("打开画图"), "打开画图，不，别打开") is None
    assert d.parse_app_turn(app_line("打开画图"), "打开画图，不用保存。").app_name == "画图"
    assert d.parse_app_turn(app_line("打开画图"), "他说打开画图只是举个例子") is None
    assert d.parse_app_turn(app_line("打开画图"), "比如，打开画图。") is None
    assert d.parse_app_turn(app_line("打开画图"), "看这个例子，例如，打开画图。") is None


def test_classic_intent_can_use_native_launch_without_mutating_the_name():
    line = 'ACT {"goal":"打开画图","evidence":"请启动系统的计算器应用"}'
    assert d.parse_desktop_turn(line, "请启动系统的计算器应用。", False).app_name == "计算器"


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
    observed = iter([3, 1, 0, 8, 8])
    desk._visible_app_window = lambda a: events.append("check") or next(observed)
    # A matching identity without painted content is insufficient.
    desk._has_painted_content = lambda h: h == 8
    assert await desk.launch_app_verified("画图", lambda: True) == ("verified", "已打开「画图」。")
    assert events == ["lookup", "check", "launch", "check", "check", "check", "check"]


@pytest.mark.asyncio
async def test_no_native_launch_after_takeover_and_no_success_for_invisible(monkeypatch):
    desk, app, events = mock_desktop(monkeypatch)
    monkeypatch.setattr(d, "_APP_VISIBLE_DEADLINE", 0.0)
    desk._visible_app_window = lambda a: 0
    assert (await desk.launch_app_verified("画图", lambda: True))[0] == "unverified"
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

def test_realtime_http_entry_gates_launch_and_uses_verified_reply(monkeypatch):
    import time

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from lamtools_core.local_models import binding
    from lamtools_core.local_models.realtime import Realtime, create_realtime_router

    monkeypatch.setattr(d, "visible_windows", lambda bounds: ())
    endpoint = binding.LiveEndpoint("strata", "vision", "http://127.0.0.1:53219/v1",
                                    "sunday-tide-compact", "test-token", lambda: True)
    monkeypatch.setattr(binding, "_live", endpoint)
    state = SimpleNamespace(endpoint=endpoint, active={"tide": True, "capability": "multimodal"})
    calls, captions = [], []

    class Desktop:
        def __init__(self, monitor):
            assert monitor == func_mock_rect
        async def open(self, goal):
            calls.append(("task", goal))
        async def launch_app_verified(self, name, live):
            assert live()
            calls.append(("app", name))
            return "verified", "已打开「计算器」。"
        def release(self):
            pass

    service = Realtime(state, subtitle=captions.append, desktop_factory=Desktop)
    async def model(_, prompt, content, ___):
        assert isinstance(content, str)
        msg = json.loads(content)
        assert msg["existing_windows"] == {}
        return (app_line("请启动计算器")
                if msg["new_user_speech"] == "请启动计算器" else "KEEP")
    service.infer = model
    app = FastAPI()
    app.include_router(create_realtime_router(service), prefix="/api/core")
    with TestClient(app, client=("127.0.0.1", 60001)) as client:
        def request(action, **kw):
            return client.post("/api/core/realtime", headers={"Origin": "http://tauri.localhost"},
                               json={"id": "f"*32, "action": action, **kw})
        assert request("start", monitor=list(func_mock_rect)).json()["state"] == "active"
        assert request("input", seq=0, text="请启动", speaking=True).status_code == 200
        assert not calls and not captions
        assert request("input", seq=1, text="计算器", speaking=True).status_code == 200
        until = time.monotonic() + 2
        while time.monotonic() < until and not captions:
            time.sleep(.005)
        assert calls == [("task", "请启动计算器"), ("app", "计算器")]
        assert captions == ["已打开「计算器」。"]
        assert request("status").json()["speaking"] is True
        assert request("stop").json()["state"] == "stopped"

@pytest.mark.asyncio
async def test_already_visible_app_is_not_relaunched(monkeypatch):
    desk, app, events = mock_desktop(monkeypatch)
    desk._existing_painted_app = lambda app: 123
    assert await desk.launch_app_verified("画图", lambda: True) == ("verified", "已经打开「画图」。")
    assert events == ["lookup"]


def test_windows_launcher_does_not_accept_shells_scripts_or_paths_from_speech(monkeypatch):
    assert not apps._package_allowed("Microsoft.WindowsTerminal_8wekyb3d8bbwe!App")
    for target in (r"C:\Windows\System32\cmd.exe", r"C:\setup.ps1", r"\\server\share\app.exe",
                   r"C:relative.exe", r"C:\Windows\..\unexpected.exe"):
        assert not apps._local_exe(target)
    monkeypatch.setattr(apps, "_catalog", lambda _: pytest.fail("Path lookup crossed the catalog boundary"))
    assert apps.resolve(r"C:\Windows\System32\calc.exe").status == "missing"
