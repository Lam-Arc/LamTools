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
from lamtools_core.local_models.realtime import Realtime, create_realtime_router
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
                                       "fixture-vision-model", "local-fixture-only", lambda: True)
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
    # Synthetic windows in this fixture are not actual Win32 HWNDs. Exercise
    # the production projection/dispatch with a deterministic identity registry.
    refs = {"w2": 48}
    def bind(hwnd):
        current = next((ref for ref, target in refs.items() if target == hwnd), None)
        if current is None:
            current = f"w{len(refs)+10}"
            refs[current] = hwnd
        return current
    tools.window_objects = SimpleNamespace(bind=bind, resolve=refs.__getitem__, close=refs.clear, app_for=lambda _: None)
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
async def test_window_ref_selects_explicit_background_while_old_foreground_remains_default(monkeypatch):
    t, frame, calls = _tools()
    native = desktop.NativeDesktop(t.session.monitor)
    t.backend = native
    t.backend_open = True
    choice = desktop.WindowChoice("w2", 48, 71, "Notes", "RegularEditor",
                                  bounds=(240, 100, 500, 300))
    t.windows = (choice,)
    _speech(t, "a", "请在后台滚动 Notes")
    assert t._view_label(t.view)["window_bounds"]["w2"] == [224, 79, 467, 236]

    async def act(view, args):
        assert args["_dispatch_live"]()
        calls.append(args)
        return "dispatched only"

    monkeypatch.setattr(native, "act", act)
    reply = await t.execute(_action("scroll", window_ref="w2", x=250, y=150, delta=2, axis="horizontal"))
    assert reply.status == "ok" and "后台输入已成功投递" in reply.content
    assert calls[0]["_window_choice"] == choice and calls[0]["background"] is True

    # The input invalidated its image, not the selected window. A second
    # action can use that same stable reference without a screenshot tool.
    monkeypatch.setattr(desktop, "visible_windows", lambda _: (choice,))
    assert (await t.execute(_action("type", window_ref="w2", text="next"))).status == "ok"
    assert calls[1]["_window_choice"] == choice and calls[1]["background"] is True

    frame()
    reply = await t.execute(_action("click", x=250, y=150))
    assert reply.status == "ok" and calls[2]["background"] is False
    assert "_window_choice" not in calls[2]

    frame()
    assert (await t.execute(_action("type", window_ref="w99", text="hello"))).status == "failed"
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_selected_window_inspection_keeps_shared_pixels_and_rebinds_current_reference(monkeypatch):
    t, _, _ = _tools()
    view = replace(t.view, jpeg="shared-monitor-image")
    chosen = desktop.WindowChoice("w2", 48, 71, "Notes", "RegularEditor", bounds=(240, 100, 500, 300))
    t._round_windows = (chosen,)
    t._round_view = t.view
    t.view = None
    current = replace(chosen, id="w3")
    async def visual():
        return SimpleNamespace(jpeg=view.jpeg), view
    async def inspect(observed, live):
        assert observed is view and live()
        return observed
    monkeypatch.setattr(t, "_visual", visual)
    monkeypatch.setattr(t, "_desktop", lambda: SimpleNamespace(inspect_observation=inspect))
    monkeypatch.setattr(desktop, "visible_windows", lambda _: (current,))
    monkeypatch.setattr(desktop.screen, "current_window", lambda _: True)
    result = await t.execute(ToolCall("read", "realtime_screen", {"window_ref":"w2"}))
    assert result.status == "ok"
    assert result.model_image_data_url == "data:image/jpeg;base64,shared-monitor-image"
    data = json.loads(result.content)
    assert data["selected_window"] == "w2"
    assert "covered content is not visible" in data["observation_scope"]
    assert t._round_windows == (chosen,)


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
    result = await t.execute(_action("open_website", host="example.org", evidence="打开例子网站"))
    if reason == "takeover":
        assert result.status == "ok" and calls
        assert "a" in t.confirmed_inputs
    else:
        assert result.status == "failed" and not calls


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

    async def native_input(call, *, work_root, cancel_before_input, expected_session):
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
    if end in ("transient_capture_gap", "user_takeover"):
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

def test_shared_projection_uses_stable_aliases_and_incremental_visible_controls(monkeypatch):
    t, _, _ = _tools()
    first = desktop.WindowChoice("w2", 48, 71, "Notes", "RegularEditor")
    other = desktop.WindowChoice("w1", 51, 72, "Other", "RegularEditor")
    monkeypatch.setattr(desktop, "visible_windows", lambda _: (first, other))
    before = t._list_windows()
    monkeypatch.setattr(desktop, "visible_windows", lambda _: (other, first))
    after = t._list_windows()
    assert [(w.hwnd, w.id) for w in before] == [(w.hwnd, w.id) for w in reversed(after)]
    # Only already-visible projection data is sent, never native UIA identities.
    items = tuple((f"e{i}", f"Displayed control {i}") for i in range(30))
    view = replace(t.view, controls=items, uia_version={"epoch":"test","version":1,
                   "snapshot":1,"truncated":False,"event_before":1,"event_after":1})
    data = t._view_label(view)
    t._control_delta(view, data, None)
    assert data["control_snapshot"]["mode"] == "full"
    changed = replace(view, controls=items[:-1]+(("e29", "Renamed control"),),
                      uia_version={**view.uia_version, "version":2,"snapshot":2})
    next_data = t._view_label(changed)
    t._control_delta(changed, next_data, data["control_snapshot"]["token"])
    assert next_data["control_snapshot"]["mode"] == "delta"
    assert next_data["control_snapshot"]["updated"] == [{"ref":"e29","name":"Renamed control"}]
    assert "controls" not in next_data and "browser_identity" not in str(next_data)
    unknown = t._view_label(changed)
    t._control_delta(changed, unknown, "unknown")
    assert unknown["control_snapshot"]["mode"] == "full"
    assert unknown["controls"]["e29"] == "Renamed control"


@pytest.mark.parametrize(("action","args"), [
    ("key_down", {"key":"ctrl"}), ("key_up", {"key":"ctrl"}),
    ("mouse_down", {"button":"left","x":100,"y":100}), ("mouse_up", {"button":"left"}),
    ("release_all", {}),
])
def test_realtime_held_input_parameters_reach_shared_action_schema(action,args):
    t, _, _ = _tools()
    assert desktop.validate_step({"action":action, **args}, t.view) == {
        "action":action, **args, "background":False}


@pytest.mark.asyncio
async def test_program_stop_invalidates_pending_callbacks_without_clearing_pure_state():
    t, _, _ = _tools()
    received = []
    async def invoke(_state, call):
        received.append(call.arguments["action"])
        # The user stops the task after the first callback. The second callback
        # must never reach the dispatcher even if the program held its name.
        t.stop_input([])
        return ToolResult(call.id, call.name, "ok", content="done")
    t.invoke_program_tool = invoke
    context = SimpleNamespace(state=object())
    call = ToolCall("program-stop", "run_code", {
        "source":"count = 19\n"
                 "tool('realtime_speech', {'action':'skip'})\n"
                 "tool('realtime_speech', {'action':'resume'})",
        "tools":["realtime_speech"],
    })
    outcome = await t.execute(call, context)
    assert outcome.status == "failed"
    assert received == ["skip"]
    continued = await t.execute(ToolCall("program-resume", "run_code", {"source":"count + 1"}), context)
    assert continued.status == "ok"
    assert json.loads(continued.content)["result"] == 20


@pytest.mark.asyncio
async def test_realtime_program_borrows_only_preselected_window(monkeypatch):
    t, _, _ = _tools()
    owner = SimpleNamespace()
    t.backend.owner = owner
    monkeypatch.setattr(desktop.session, "current", lambda: owner)
    t.selected_windows["w2"] = t.windows[0]
    calls = []
    async def invoke(_state, call):
        calls.append(call.arguments)
        return ToolResult(call.id, call.name, "ok", content="done")
    t.invoke_program_tool = invoke
    context = SimpleNamespace(state=object())
    for args in [
        {"action":"launch_app","app_name":"Example"},
        {"action":"key","keys":["f5"]},
        {"action":"type","window_ref":"w999","text":"not selected"},
        {"action":"type","window_ref":"w2","text":"selected"},
    ]:
        result = await t.execute(ToolCall("code", "run_code", {
            "source":"tool('realtime_desktop', " + repr(args) + ")",
            "tools":["realtime_desktop"],
        }), context)
        assert result.status == ("ok" if args.get("window_ref") == "w2" else "failed")
    assert calls == [{"action":"type","window_ref":"w2","text":"selected"}]
    assert (await t.execute(ToolCall("code", "run_code", {
        "source":"tool('realtime_desktop', {'action':'open_website','url':'https://example.org'})",
        "tools":["realtime_desktop"],
    }), context)).status == "failed"


@pytest.mark.asyncio
async def test_app_windows_returns_only_already_bound_still_shared_members(monkeypatch):
    t, _, _ = _tools()
    listed = replace(t.windows[0], app_ref="test-app")
    outside = replace(listed, id="w9", hwnd=99)
    t.windows = (listed, outside)
    unbound = replace(listed, id="new", hwnd=100)
    monkeypatch.setattr(desktop, "visible_windows", lambda _: (listed, unbound))
    result = await t.execute(_action("app_windows", app_ref="test-app"))
    assert result.status == "ok"
    assert json.loads(result.content) == {"app_ref":"test-app","windows":["w2"]}


@pytest.mark.asyncio
async def test_automatic_observation_waits_after_last_tool_in_desktop_batch(monkeypatch):
    rt, frame, calls = _tools()
    captured = []
    sample = SimpleNamespace(window=None, jpeg="new-image", captured_at=1)
    class Source:
        closed = disconnected = False
        def latest(self, **kwargs):
            return sample
        async def fresh(self, *, after=0.0):
            captured.append((time.monotonic(), after))
            return sample
    rt.session.screen = Source()
    monkeypatch.setattr(desktop.NativeDesktop, "sample_view", lambda s: None)
    # First conversational observation has no settling delay.
    assert await rt.automatic_shared_message([])
    assert captured[0][1] == 0
    _speech(rt, "a", "type and click")
    frame()
    assert (await rt.execute(_action("click", x=50, y=100))).status == "ok"
    first_deadline = rt._automatic_observation_after
    frame()
    assert (await rt.execute(_action("type", text="sample"))).status == "ok"
    last_deadline = rt._automatic_observation_after
    assert last_deadline >= first_deadline
    # Neither tool was stalled by a screenshot of its own.
    assert len(captured) == 1
    output = await rt.automatic_shared_message([])
    assert output and output.content[-1]["image_url"]["url"].endswith("new-image")
    assert len(captured) == 2
    assert captured[-1][0] >= captured[-1][1] == last_deadline
    assert captured[-1][0] >= rt.after_action + .3
    assert rt._automatic_observation_after == 0
    # Subsequent replies do not get another 300ms delay.
    assert await rt.automatic_shared_message([])
    assert captured[-1][1] == rt.after_action
