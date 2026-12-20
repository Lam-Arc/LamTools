from lamtools_core.local_models import realtime_agent as main
"""Replay committed speech through Sunday's ordinary realtime HTTP/model/tool route."""
import json
import threading
import time

import pytest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from dataclasses import replace
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from lamtools_core.local_models import binding, realtime_capture as screen, realtime_desktop as desktop
from lamtools_core.local_models.realtime import MODEL_ID, Realtime, create_realtime_router
from lamtools_core.local_models.realtime_agent import RealtimeMainAgent, _Message, _RealtimeTools
from lamtools_core.runtime import RuntimeTaskRegistry
from lamtools_core.tool import ToolCall, ToolResult


# Five actual model-visible messages from the original 32.12s replay; the next
# STT turn begins before the request to open the site finally reaches desktop.
_ORIGINAL_NODES = (
    (0, 22, 6560, "请在浏览器打开 B 站，也就是哔哩哔哩官网，"),
    (0, 25, 8320, "然后，"),
    (0, 37, 12160, "嗯，我想一下，先不着急，"),
    (0, 84, None, "我还在接着说，今天就从能看懂的内容开始吧，搜索高等数学，请打开搜索结果里的第一个视频。我继续说"),
    (1, 27, None, "这只是看看能不能正常播放，可以等画面真正动起来再告诉我"),
)


def test_original_audio_messages_keep_the_requested_website_after_stt_turn_rolls(monkeypatch, fake_native_monitor):
    display = screen.Display("REPLAY-MONITOR", (0, 0, 960, 640))
    fake_native_monitor(display)
    monkeypatch.setattr(screen.win32, "IS_WINDOWS", True)
    requests, received, captions = [], [], []

    class Provider(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(body)
            if len(requests) == len(_ORIGINAL_NODES):
                delta = {"tool_calls": [{"index": 0, "id": "open-site", "type": "function", "function": {
                    "name": "realtime_desktop", "arguments": json.dumps({
                        "action": "open_website", "host": "www.bilibili.com",
                    }),
                }}]}
                outcome = "tool_calls"
            else:
                delta = {"content": "WAIT"}
                outcome = "stop"
            payload = ("data: " + json.dumps({"choices": [{"index": 0, "delta": delta,
                                                            "finish_reason": outcome}]}) + "\n\ndata: [DONE]\n\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    class Desktop:
        def __init__(self, bounds, source):
            assert bounds == display.bounds and source.display == display

        async def open_realtime(self, goal, authority):
            assert authority()

        async def open_web_verified(self, host, live):
            assert live()
            received.append(host.host)
            return "verified", "测试浏览器已显示指定站点。"

        def release(self):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as provider:
        thread = threading.Thread(target=provider.serve_forever, daemon=True)
        thread.start()
        endpoint = binding.LiveEndpoint("strata", "fixture", f"http://127.0.0.1:{provider.server_port}/v1",
                                       MODEL_ID, "local-fixture-only", lambda: True)
        monkeypatch.setattr(binding, "_live", endpoint)
        registry = RuntimeTaskRegistry()
        service = Realtime(SimpleNamespace(endpoint=endpoint, active={"tide": True, "capability": "multimodal"}),
            subtitle=captions.append, desktop_factory=Desktop,
            main_agent_factory=lambda owner, session: RealtimeMainAgent(owner, session, registry))
        app = FastAPI()
        token = "test-native"
        app.include_router(create_realtime_router(service, native_token=token), prefix="/api/core")

        def until(check):
            stop_at = time.monotonic() + 12
            while not check():
                assert time.monotonic() < stop_at, "realtime replay did not reach the expected frame/model step"
                time.sleep(.01)

        try:
            with TestClient(app, client=("127.0.0.1", 51000)) as browser:
                def post(action, **fields):
                    reply = browser.post("/api/core/realtime", headers={"X-Sunday-Models": token} if action == "start" else {"Origin": "http://tauri.localhost"},
                                         json=dict(action=action, id="3" * 32, **fields))
                    assert reply.status_code == 200, reply.text
                    return reply.json()

                post("start", nativeDisplay={"name": display.name, "bounds": display.bounds})
                until(lambda: post("status").get("firstFrameReceivedAt"))
                for n, (turn, offset, pause, text) in enumerate(_ORIGINAL_NODES):
                    boundary = dict(turn=turn, offset=offset, reason="aligned_pause" if pause else "turn_end")
                    if pause is not None:
                        boundary["audio_ms"] = pause
                    assert post("input", seq=n, text=text, speaking=pause is not None, speechNode=boundary)[
                        "speechReceipt"] == {"turn": turn, "offset": offset}
                    until(lambda: len(requests) > n and not service.session.main_agent.running)
                post("stop")
                assert len(requests) == 6
                assert received == ["www.bilibili.com"], requests[-1]["messages"][-2]
                assert "测试浏览器已显示指定站点" in str(requests[-1]["messages"])
        finally:
            provider.shutdown()
            thread.join(2)


def _tools(*, browser=False):
    owner = SimpleNamespace(error=None, monitor=(0, 0, 960, 640), screen=None,
                            frame=SimpleNamespace(captured_at=round(time.time() * 1000)))
    service = SimpleNamespace(session=owner)
    tools = _RealtimeTools(service, owner)
    calls = []

    class NativeBoundary:
        def release(self):
            pass

        async def act(self, view, args):
            calls.append((view.hwnd if view else None, args["action"], args.get("text")))
            return "reached the exact target"

        async def focus_existing(self, window, live):
            assert live()
            calls.append(("focus", window.hwnd, window.pid))
            return "verified", "target foreground"

        async def open_web_verified(self, host, live):
            assert live()
            calls.append(("web", host.host))
            return "verified", "observed"

    tools.backend = NativeBoundary()
    tools.backend_open = True

    def frame(hwnd=17, pid=61, ref="latest"):
        sample = SimpleNamespace(started_at=time.monotonic(), window=SimpleNamespace(
            class_name="Chrome_WidgetWin_1" if browser else "RegularEditor"))
        tools.view = desktop.View("", 896, 504, hwnd, "Current document", b"test", 3, pid=pid, sample=sample)
        tools.view_id = ref
        tools.windows = (desktop.WindowChoice("w2", 48, 71, "Notes - title changed", "RegularEditor"),)

    frame()
    return tools, frame, calls


def _speech(tools, id_, text, turn=0):
    tools.append_user_messages([_Message(id_, text, {"turn": turn})])


def _action(action, **fields):
    return ToolCall("tool", "realtime_desktop", {"action": action, **fields})


@pytest.mark.asyncio
async def test_other_website_in_a_compound_request_does_not_need_a_separate_navigation_clause():
    t, _, calls = _tools()
    _speech(t, "a", "请在浏览器打开 Wikipedia 并搜索如何用罗马数字表示 276")
    assert (await t.execute(_action("open_website", host="www.wikipedia.org"))).status == "ok"
    assert calls == [("web", "www.wikipedia.org")]


@pytest.mark.asyncio
async def test_editor_actions_use_this_rounds_target_and_focus_uses_actual_window_reference():
    t, frame, calls = _tools()
    _speech(t, "first", "把这一行改成你建议的短标题")
    assert (await t.execute(_action("click", frame_id="latest", x=50, y=100))).status == "ok"
    _speech(t, "second", "再把它写得简洁一点", turn=1)
    frame()
    assert (await t.execute(_action("replace_text", frame_id="latest", x=50, y=100, text="讨论提纲",
                                    evidence="material copied from some earlier model message"))).status == "ok"
    frame(hwnd=48, pid=71)
    assert (await t.execute(_action("key", frame_id="latest", keys=["right"]))).status == "ok"
    frame()
    assert (await t.execute(_action("focus", frame_id="latest", ref="w8"))).status == "failed"
    assert (await t.execute(_action("focus", frame_id="latest", ref=48))).status == "blocked"
    _speech(t, "next", "下一段去左边那份继续", turn=2)
    assert (await t.execute(_action("focus", frame_id="old", ref="w2", evidence="mismatching window title"))).status == "ok"
    frame(hwnd=48, pid=71)
    assert (await t.execute(_action("key", frame_id="latest", keys=["right"]))).status == "ok"
    assert calls == [(17, "click", None), (17, "replace_text", "讨论提纲"),
                     (48, "key", None), ("focus", 48, 71), (48, "key", None)]


@pytest.mark.asyncio
async def test_visible_search_field_does_not_treat_search_query_as_speech_policy():
    t, _, calls = _tools(browser=True)
    _speech(t, "book", "站内找一本名字叫《不要回车》的书")
    assert (await t.execute(_action("type_and_submit", frame_id="latest", text="不要回车"))).status == "ok"
    assert calls == [(17, "type_and_submit", "不要回车")]


@pytest.mark.asyncio
@pytest.mark.parametrize("host", ["javascript:alert(1)", "file:///C:/Windows", "127.0.0.1", "images.local",
                                 "wikipedia.org@else.org", "wikipedia.org/search", "wikipedia.org:88"])
async def test_public_browser_action_does_not_turn_into_system_or_nonpublic_navigation(host):
    t, _, calls = _tools()
    _speech(t, "a", "看一下那个网页")
    assert (await t.execute(_action("open_website", host=host))).status == "blocked"
    assert not calls


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["no_confirmed_user_message", "cancel", "sharing_revoked", "new_session", "takeover"])
async def test_ordinary_website_action_cannot_use_an_ended_or_user_owned_input_scope(reason):
    t, _, calls = _tools()
    if reason != "no_confirmed_user_message":
        _speech(t, "a", "看那个网页")
    if reason == "cancel":
        t.stop_input([_Message("stop", "取消任务", {"turn": 1})])
    if reason == "sharing_revoked":
        t.session.frame = None
    if reason == "new_session":
        t.service.session = SimpleNamespace()
    if reason == "takeover":
        t.backend.owner = SimpleNamespace(state="running", input_in_flight=lambda: False, user_took_over=lambda: True,
                                          stop=lambda _, **__: None)
        t.watch_input_authority([])
    assert (await t.execute(_action("open_website", host="example.org", evidence="打开例子网站"))).status == "failed"
    assert not calls


@pytest.mark.asyncio
@pytest.mark.parametrize("native_class", ["ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"])
async def test_native_focus_still_does_not_dispatch_to_terminal_class(monkeypatch, native_class):
    native = desktop.NativeDesktop((0, 0, 960, 640))
    choice = desktop.WindowChoice("w2", 48, 71, "Ordinary-looking title", native_class)

    async def should_not_dispatch(*_args, **_kwargs):
        pytest.fail("terminal acquired the native ordinary input dispatcher")

    monkeypatch.setattr(desktop.tools, "handle", should_not_dispatch)
    with pytest.raises(desktop.DesktopStopped) as error:
        await native.focus_existing(choice, lambda: True)
    assert error.value.reason == "restricted_input_target"

@pytest.mark.asyncio
@pytest.mark.parametrize(("change", "expected"), [
    ("same", "ok"), ("different_pixels", "ok"), ("no_recent_capture", "ok"), ("no_observation", "ok"),
    ("simpler_key", "ok"), ("screen_layout", "failed"), ("moved_window", "ok"),
    ("other_visible_window", "ok"), ("changed_process", "ok"), ("changed_scale", "ok"),
    ("stopped", "failed"),
])
async def test_native_dispatch_depends_on_actual_target_not_image_age_or_content(monkeypatch, fake_native_monitor, change, expected):
    rt, _, _ = _tools()
    display = screen.Display("LAB", (0, 0, 960, 640))
    state = fake_native_monitor(display)
    old = replace(screen.capture_display(display, 1, None), started_at=time.monotonic()-20)
    src = screen.NativeScreen(display, lambda: True, lambda _: None)
    if change == "different_pixels":
        state.color = (80, 180, 103)
        live = screen.capture_display(display, 2, old)
        assert old.digest != live.digest
        src._sample = live
    elif change != "no_recent_capture":
        src._sample = old
    if change == "moved_window":
        state.info.x += 20
    if change == "changed_process":
        state.info.pid += 1
    if change == "changed_scale":
        state.monitor.scale = 2.0
    if change == "screen_layout":
        state.monitor.width -= 20
    if change == "stopped":
        src.stop()
    async def no_extra_capture(**_):
        pytest.fail("ordinary input recaptured the desktop to approve the pixels")
    monkeypatch.setattr(src, "fresh", no_extra_capture)
    if change == "other_visible_window":
        monkeypatch.setattr(desktop.win32, "window_from_point",
                            lambda *_: pytest.fail("an ordinary click should let Windows route its own hit"))
    rt.session.screen = src
    rt._round_view = desktop.NativeDesktop.sample_view(old)
    if change == "no_observation":
        rt._invalidate_view()
    native = rt.backend = desktop.NativeDesktop(display.bounds, src)
    monkeypatch.setattr(native, "_require_owner",
                        lambda: SimpleNamespace(note_frame=lambda _: None, note_target=lambda _: None))
    calls = []

    async def native_input(call, *, work_root, cancel_before_input):
        if cancel_before_input():
            return ToolResult(call.id, call.name, "failed", content="target not found")
        calls.append(call.arguments)
        return ToolResult(call.id, call.name, "ok", content="system dispatch")

    monkeypatch.setattr(desktop.tools, "handle", native_input)
    _speech(rt, "one", "在这个窗口执行当前动作。")
    tool = _action("key", keys=["l", "control"]) if change == "simpler_key" else _action(
        "click", x=50, y=100, frame_id="a label that is not the one the model saw")
    result = await rt.execute(tool)
    assert result.status == expected
    if change == "simpler_key":
        assert calls == [{"action": "key", "keys": ["ctrl", "l"], "background": False}]
    else:
        assert calls == ([{"action": "click", "x": 50, "y": 100, "background": False}] if expected == "ok" else [])


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["f5", "f6", "f11"])
async def test_ordinary_application_keys_are_advertised_and_reach_the_real_input_boundary(key):
    t, _, calls = _tools()
    _speech(t, "key", "把当前普通应用的页面重新整理一下。")
    schema = next(x["function"] for x in t.model_tools() if x["function"]["name"] == "realtime_desktop")
    options = schema["parameters"]["properties"]["keys"]["items"]["enum"]
    assert key in options and "win" not in options and "enter" not in options
    assert (await t.execute(_action("key", frame_id="latest", keys=[key]))).status == "ok"
    assert calls == [(17, "key", None)]


@pytest.mark.asyncio
async def test_public_url_path_passes_as_a_real_browser_object_and_pending_is_not_a_refusal():
    t, _, calls = _tools()
    _speech(t, "open", "打开那篇公开文章然后告诉我。")
    async def open_web(target, live):
        assert live() and target.url == "https://www.example.org/reference/start?q=2"
        assert target.matches("www.example.org", target.url)
        assert not target.matches("www.example.org", "https://www.example.org/another-page")
        calls.append(target.url)
        return "pending", "已请求打开，尚未核实画面。"
    t.backend.open_web_verified = open_web
    result = await t.execute(_action("open_website", url="https://www.example.org/reference/start?q=2"))
    assert result.status == "ok" and "尚未核实" in result.content
    assert calls == ["https://www.example.org/reference/start?q=2"]


@pytest.mark.parametrize(("text", "allowed"), [
    ("What is the derivative?", True), ("课件 #4", True), ("examples?", True),
    ("https://example.org/resources/item?q=4", True), ("javascript:alert(1)", False),
    ("file:///C:/temp/index.html", False), ("127.0.0.1", False), ("https://hidden.local/", False),
])
def test_real_search_punctuation_is_not_confused_with_an_executable_url(text, allowed):
    assert desktop.ordinary_address_literal(text) is allowed


@pytest.mark.asyncio
async def test_literal_input_inherits_the_existing_desktop_backends_capacity_without_injecting_enter():
    t, frame, calls = _tools()
    _speech(t, "type", "把那段普通文字写进这个编辑器。")
    text = "完整普通段落。" * 66
    assert len(text) > 240
    assert (await t.execute(_action("type", frame_id="latest", text=text))).status == "ok"
    frame()
    assert (await t.execute(_action("type", frame_id="latest", text="one\ntwo"))).status == "blocked"
    assert (await t.execute(_action("key", frame_id="latest", keys=["enter"]))).status == "blocked"
    assert calls == [(17, "type", text)]


def test_tool_metadata_matches_native_shortcuts_and_wheel_steps():
    t, _, _ = _tools()
    params = t.model_tools()[-1]["function"]["parameters"]["properties"]
    assert params["keys"]["maxItems"] == 4
    assert params["delta"]["minimum"] == -12 and params["delta"]["maximum"] == 12
    assert "wheel" in params["delta"]["description"].lower()
    for keys, expected in [
        (["a", "control"], ["ctrl", "a"]),
        (["t", "Shift", "Ctrl"], ["ctrl", "shift", "t"]),
        (["alt", "ArrowLeft"], ["alt", "left"]),
        (["Control", "L"], ["ctrl", "l"]),
    ]:
        assert desktop.validate_step({"action": "key", "keys": keys}, t.view)["keys"] == expected
    for keys in (["shift", "enter"], ["shift", "alt"], ["a", "b"], ["ctrl", "control", "v"], ["win", "r"]):
        assert desktop.validate_step({"action": "key", "keys": keys}, t.view) is None
    assert set(desktop.SUPPORTED_REALTIME_KEYS) - desktop._KEY_ALIASES.keys() <= desktop.win32.VK_NAMES.keys()
    assert desktop.validate_step({"action":"replace_text","x":55,"y":21,"text":"普通内容"*201}, t.view) is not None


@pytest.mark.asyncio
@pytest.mark.parametrize(("action", "parameters"), [
    ("scroll", {"x":55,"y":92,"delta":-3}),
    ("drag", {"from_x":55,"from_y":92,"to_x":60,"to_y":98}),
    ("replace_text", {"x":55,"y":92,"text":"普通编辑"}),
    ("type", {"text":"普通输入"}),
    ("key", {"keys":["f5"]}),
])
async def test_ordinary_actions_bind_to_the_round_observation_without_a_number(monkeypatch, action, parameters):
    rt, _, calls = _tools()
    now = time.monotonic()
    display = screen.Display("LAB", (0, 0, 960, 640))
    win = screen.Window(17, 61, (0, 0, 900, 600), "RegularEditor", 3)
    original = screen.Sample(3, now-.2, 1, display, 1., 896, 504, "jpeg", b"raw", win, "document", True)
    current = replace(original, seq=4, started_at=now)

    class Source:
        closed = disconnected = False
        selected = original
        async def fresh(self, **_):
            return self.selected
        def latest(self, **_):
            return self.selected

    src = Source()
    monkeypatch.setattr(screen, "current_window", lambda sample: object())
    monkeypatch.setattr(desktop, "visible_windows", lambda _: ())
    rt.session.screen = src
    rt._invalidate_view()
    _speech(rt, "spoken", "按我刚才说的帮我操作当前窗口")
    assert await rt.automatic_shared_message([])
    src.selected = current
    result = await rt.execute(_action(action, **parameters))
    assert result.status == "ok"
    assert calls == [(17, action, parameters.get("text"))]


@pytest.mark.asyncio
@pytest.mark.parametrize("end", ["transient_capture_gap", "share_disconnected", "share_closed", "user_takeover"])
async def test_temporary_capture_gap_does_not_reset_an_active_confirmed_goal(end):
    rt, frame, calls = _tools()
    _speech(rt, "spoken", "请继续执行我刚才说的浏览器操作。")
    state = SimpleNamespace(
        closed=end=="share_closed", disconnected=end=="share_disconnected",
        latest=lambda **_: None,
    )
    rt.session.screen = state
    owner = SimpleNamespace(state="running", input_in_flight=lambda: False,
                            user_took_over=lambda: end=="user_takeover", stop=lambda *_a, **_k: None)
    rt.backend.owner = owner
    epoch = rt.input_epoch
    rt.watch_input_authority([])
    if end == "transient_capture_gap":
        assert rt.input_epoch == epoch and "spoken" in rt.confirmed_inputs
        rt._invalidate_view()
        assert (await rt.execute(_action("click", frame_id="latest", x=50, y=100))).status == "ok"
        assert calls == [(None, "click", None)] and "spoken" in rt.confirmed_inputs
        state.latest = lambda **_: object()
        frame()
        assert (await rt.execute(_action("click", frame_id="latest", x=50, y=100))).status == "ok"
        assert calls == [(None,"click",None),(17,"click",None)]
    else:
        assert not rt.confirmed_inputs and rt.input_epoch > epoch
        assert (await rt.execute(_action("click", frame_id="latest", x=50, y=100))).status == "failed"
        assert not calls
