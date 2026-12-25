import asyncio
import base64
import io
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from lamtools_core.local_models import realtime as rt, realtime_desktop as desktop
from lamtools_core.local_models.realtime_agent import _Message, _RealtimeTools, _STOP_ACTION
from lamtools_core.tool import ToolCall, ToolResult
from PIL import Image

def jpeg(color):
    buffer = io.BytesIO()
    Image.new("RGB", (48, 32), color).save(buffer, "JPEG")
    return base64.b64encode(buffer.getvalue()).decode()


def setup():
    session = SimpleNamespace(error=None, monitor=(0,0,480,320), main_agent=None, screen=None, frame=object())
    tools = _RealtimeTools(SimpleNamespace(session=session), session)
    tools._shared_current = lambda: object()
    tools.backend = object()
    seen = []
    async def native():
        async def act(view, args):
            seen.append((view.hwnd, args))
            return "observed delivery"
        return SimpleNamespace(act=act)
    tools._native = native
    return tools, seen


def frame(tools, hwnd=7, generation="current"):
    tools.backend = object()
    tools.view = desktop.View("",48,32,hwnd,"Shared window",b"current",0)
    tools.view_id = generation


def key(value, **fields):
    return ToolCall("one","realtime_desktop", {"action":"key","frame_id":"current","keys":[value], **fields})


@pytest.mark.asyncio
async def test_current_spoken_task_has_no_model_quote_or_key_count_but_preserves_scope():
    tools, seen = setup()
    frame(tools)
    assert (await tools._execute(key("ArrowLeft", evidence="on screen: press left"))).status == "failed"
    tools.append_user_messages([_Message("1","观察棋盘，",{"turn":4})])
    tools.append_user_messages([_Message("2","把可以合并的方块凑到一起",{"turn":4})])
    assert len(tools.confirmed_inputs) == 2
    assert (await tools._execute(key("ArrowLeft"))).status == "ok"
    frame(tools, hwnd=8)
    assert (await tools._execute(key("ArrowDown"))).status == "ok"
    frame(tools)
    assert (await tools._execute(key("Enter"))).status == "blocked"
    assert (await tools._execute(key("unsupported-key"))).content.endswith("keys: unsupported_key_token")
    assert (await tools._execute(key("ArrowDown"))).status == "ok"
    assert [(hwnd, args["keys"]) for hwnd,args in seen] == [(7, ["left"]), (8, ["down"]), (7, ["down"])]


@pytest.mark.asyncio
async def test_stop_invalidates_queued_action_not_goal_suffix():
    assert not _STOP_ACTION.fullmatch("然后停手")
    assert _STOP_ACTION.fullmatch("停手。")
    tools, seen = setup()
    frame(tools)
    tools.append_user_messages([_Message("task","先把方块合并，然后停手",{"turn":0})])
    original = tools._native
    waiting, allow = asyncio.Event(), asyncio.Event()
    async def stalled():
        waiting.set()
        await allow.wait()
        return await original()
    tools._native = stalled
    task = asyncio.create_task(tools._execute(key("ArrowDown")))
    await asyncio.wait_for(waiting.wait(), 2)
    tools.backend = None
    tools.stop_input([_Message("stop","停手",{"turn":1})])
    allow.set()
    assert (await task).status == "failed"
    assert not seen


@pytest.mark.asyncio
async def test_frame_decode_does_not_block_or_drop_ordered_speech_and_old_api_survives(monkeypatch):
    service = rt.Realtime(SimpleNamespace(endpoint=None,active={}))
    session_id = "a"*32
    session = service.session = rt.Conversation(session_id, SimpleNamespace())
    accepted = []
    session.main_agent = SimpleNamespace(accept=lambda *a,**k:accepted.append((a,k)))
    started, release = threading.Event(), threading.Event()
    original = rt._check_jpeg
    picture = jpeg("purple")
    def held(value):
        if value == picture:
            started.set()
            assert release.wait(3)
        return original(value)
    monkeypatch.setattr(rt, "_check_jpeg", held)
    now = int(time.time()*1000)
    task = asyncio.create_task(service.dispatch({"id":session_id,"action":"frame","seq":99,"frame":picture,"capturedAt":now}))
    try:
        async with asyncio.timeout(2):
            while not started.is_set():
                await asyncio.sleep(.002)
        result = await service.dispatch({"id":session_id,"action":"input","seq":1,"text":"请合并方块","speaking":False,
          "speechNode":{"turn":0,"offset":5,"reason":"turn_end"}})
        assert result["speechReceipt"] == {"turn":0,"offset":5}
        assert accepted and not task.done()
        with pytest.raises(HTTPException) as exc:
            await service.dispatch({"id":session_id,"action":"frame","seq":100,"frame":"broken","capturedAt":now})
        assert exc.value.status_code == 400
        assert len(accepted) == 1
    finally:
        release.set()
        await task
    result = await service.dispatch({"id":session_id,"action":"input","seq":2,"frame":jpeg("orange"),"capturedAt":now})
    assert result["firstFrameReceivedAt"]

def test_realtime_owned_lease_outlives_old_sixty_seconds_twelve_steps_and_revokes(monkeypatch):
    from lamtools_core.computer_use import session
    now = [100.0]
    live = [True]
    monkeypatch.setattr(session, "_current", None)
    monkeypatch.setattr(session, "time", SimpleNamespace(monotonic=lambda:now[0], time=lambda:now[0]))
    realtime = session.start_realtime("当前共享任务", authority=lambda:live[0])
    assert realtime.deadline == 0 and realtime.max_steps is None
    assert realtime.run_input("key", lambda:"first") == "first"
    now[0] += 91
    for number in range(20):
        assert realtime.run_input("key", lambda:"next") == "next"
    assert realtime.status()["steps"] == 21
    live[0] = False
    with pytest.raises(session.GuardError, match="实时共享已停止"):
        realtime.run_input("key", lambda:pytest.fail("revoked sharing leaked a key"))
    assert realtime.state == "stopped"

    # A normal tool starts with its original independent scope and limits.
    ordinary = session.start("普通桌面任务", max_steps=12, timeout_seconds=60)
    assert ordinary.max_steps == 12 and ordinary.deadline == now[0]+60
    now[0] += 61
    with pytest.raises(session.GuardError) as exc:
        ordinary.run_input("key", lambda:pytest.fail("ordinary time limit leaked a key"))
    assert exc.value.reason == "session_deadline"


def test_real_time_lease_survives_ordinary_user_input(monkeypatch):
    from lamtools_core.computer_use import session
    monkeypatch.setattr(session, "_current", None)
    realtime = session.start_realtime("动作", authority=lambda:True)
    monkeypatch.setattr(session.Session, "user_took_over", lambda _:True)
    assert realtime.run_input("key", lambda: "delivered") == "delivered"
    assert realtime.state == "running" and not realtime.stopped_by_user
    realtime.stop("explicit user stop", by_user=True)
    with pytest.raises(session.StoppedByUser):
        realtime.run_input("key", lambda:pytest.fail("explicit stop leaked a key"))

@pytest.mark.asyncio
async def test_nonbrowser_native_destination_does_not_support_combined_browser_submit(monkeypatch):
    tools, seen = setup()
    frame(tools)
    native = desktop.NativeDesktop((0, 0, 480, 320))
    view = desktop.View("", 48, 32, 7, "Editor", b"pixels", 9, sample=object())
    tools.view = view
    monkeypatch.setattr(native, "_require_owner", lambda: object())
    monkeypatch.setattr(desktop.win32, "last_input_tick", lambda: 9)
    monkeypatch.setattr(native, "_view_info", lambda *_: SimpleNamespace(class_name="RegularEditor"))
    async def ordinary_native():
        return native
    ordinary_fixture = tools._native
    tools._native = ordinary_native
    tools.append_user_messages([_Message("search","搜索高等数学",{"turn":9,"reason":"turn_end"})])
    denied = await tools._execute(ToolCall("bad","realtime_desktop",
        {"action":"type_and_submit","text":"高等数学","frame_id":"current","evidence":"搜索高等数学"}))
    assert denied.status == "failed"
    assert not seen
    frame(tools)
    tools._native = ordinary_fixture
    typed = await tools._execute(ToolCall("good","realtime_desktop",
        {"action":"type","text":"高等数学","frame_id":"current"}))
    assert typed.status == "ok"
    assert len(seen) == 1 and seen[0][1]["action"] == "type"


@pytest.mark.asyncio
async def test_real_native_terminal_window_is_not_a_generic_input_route(monkeypatch):
    native = desktop.NativeDesktop((0,0,480,320))
    monkeypatch.setattr(native, "_require_owner", lambda:
                        SimpleNamespace(note_frame=lambda _:None, note_target=lambda _:None))
    monkeypatch.setattr(native, "_display_matches", lambda:True)
    monkeypatch.setattr(desktop.win32, "foreground_window", lambda:11)
    monkeypatch.setattr(desktop, "_has_foreground_on", lambda *_: SimpleNamespace(class_name="ConsoleWindowClass"))
    async def send(call, *, work_root, cancel_before_input, expected_session):
        assert cancel_before_input()
        return ToolResult(call.id, call.name, "failed", content="not sent")
    monkeypatch.setattr(desktop.tools, "handle", send)
    view = desktop.View("",48,32,11,"arbitrary title",b"hash",7)
    with pytest.raises(desktop.DesktopStopped) as exc:
        await native.act(view, {"action":"key","keys":["left"]})
    assert exc.value.reason == "restricted_input_target"
