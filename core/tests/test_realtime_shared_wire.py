"""One native sample goes through the real Sunday and model HTTP routes."""
import asyncio
import base64
import io
import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from PIL import Image
from lamtools_core.computer_use import session as sessions
from lamtools_core.local_models import binding, realtime_capture as screen, realtime_desktop as desktop
from lamtools_core.local_models.realtime import Realtime, create_realtime_router
from lamtools_core.local_models.realtime_agent import RealtimeMainAgent
from lamtools_core.runtime import RuntimeTaskRegistry
from lamtools_core.tool import ToolCall


def wire_images(body):
    return [part["image_url"]["url"] for row in body["messages"] for part in
            (row["content"] if isinstance(row.get("content"), list) else [])
            if part["type"] == "image_url"]


@pytest.mark.asyncio
async def test_single_win_capture_rounds_through_real_http_and_input(monkeypatch, fake_native_monitor):
    requests, captions, snapshots, clicks, copies, owner_during_model = [], [], [], [], [], []
    freshness, arrival = [], []
    origins = {"origin": "http://tauri.localhost"}
    token = {"X-Sunday-Models": "local-native-fixture-secret"}
    display = screen.Display("TEST-PHYSICAL-DISPLAY", (-960, -16, 960, 640))
    bounds = display.bounds
    native = {"name": display.name, "bounds": list(bounds)}
    state = fake_native_monitor(display)
    monkeypatch.setattr(screen.win32, "IS_WINDOWS", True)
    monkeypatch.setattr(sessions, "_current", None)
    monkeypatch.setattr(screen.win32, "root_window", lambda hwnd: hwnd)
    monkeypatch.setattr(screen.win32, "window_from_point", lambda *_: state.info.hwnd)
    monkeypatch.setattr(screen.win32, "cursor_position", lambda: (0, 0))
    monkeypatch.setattr(screen.win32, "capture_rect", lambda *_: pytest.fail("A second GDI capture path was invoked"))
    monkeypatch.setattr(screen.win32, "input_since", lambda *_: 0)
    monkeypatch.setattr(desktop, "visible_windows", lambda _: ())
    # Keep deterministic request-driven capture for the count. There is a
    # separate pump/snapshot lifetime test. No freshness policy is overridden.
    monkeypatch.setattr(screen, "SAMPLE_INTERVAL", 10.0)
    monkeypatch.setattr(desktop.NativeDesktop, "_accessibility", lambda *_, **kwargs: ((), None, False, (), 0))
    original_fresh = screen.NativeScreen.fresh
    async def fresh(self, **kwargs):
        called = time.monotonic()
        old = self.latest()
        result = await original_fresh(self, **kwargs)
        freshness.append((called, kwargs, old.seq if old else None,
                          result.seq if result else None, called-old.started_at if old else None))
        return result
    monkeypatch.setattr(screen.NativeScreen, "fresh", fresh)
    size = screen.frame_size(bounds[2], bounds[3])
    edge = driver = browser = None
    game_score = 0
    loop = asyncio.get_running_loop()

    if executable := os.environ.get("SUNDAY_CLEAN_TEST_EDGE"):
        from playwright.async_api import async_playwright
        driver = await async_playwright().start()
        browser = await driver.chromium.launch(executable_path=executable, headless=True,
                                                args=["--disable-background-networking"])
        edge = await browser.new_page(viewport={"width":size[0], "height":size[1]})
        await edge.route("**/*", lambda route: route.abort())
        await edge.set_content("""<style> body{background:#14253f;color:white}
            button{position:absolute;left:340px;top:260px;width:100px;height:90px}</style>
            <main><h1>Local keyboard and pointer fixture</h1><output id=score>0</output>
            <button id=tile onclick="score.value=4;document.body.style.backgroundColor='#177747'">Tile</button></main>""")

    async def pixels():
        if edge is None:
            return Image.new("RGB", size, "navy" if game_score == 0 else "green").tobytes("raw", "BGRX")
        data = await edge.screenshot(type="png")
        with Image.open(io.BytesIO(data)) as picture:
            assert picture.size == size
            return picture.convert("RGB").tobytes("raw", "BGRX")

    # Interpose only the OS boundary, not the native capture window/geometry
    # pairing, per-round image construction, nor the concrete input dispatcher.
    screen_pixels = await pixels()
    def sample(_monitor, w, h):
        assert (w, h) == size
        copies.append(time.monotonic())
        return screen_pixels
    monkeypatch.setattr(screen.win32, "sample_physical_display", sample)

    async def click_page(x, y):
        nonlocal game_score, screen_pixels
        if edge is not None:
            mapped = ((x-bounds[0])*size[0]/bounds[2], (y-bounds[1])*size[1]/bounds[3])
            await edge.mouse.click(*mapped)
            assert await edge.locator("#score").inner_text() == "4"
        game_score = 4
        state.tick += 1
        screen_pixels = await pixels()

    def click(x, y, **_):
        clicks.append((x, y, time.monotonic()))
        asyncio.run_coroutine_threadsafe(click_page(x, y), loop).result(timeout=5)
    monkeypatch.setattr(screen.win32, "mouse_click", click)

    class Provider(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *_):
            pass
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(body)
            arrival.append(time.monotonic())
            snapshots.append(len(copies))
            owner_during_model.append(sessions.current())
            n = len(requests)
            label = json.loads(body["messages"][-1]["content"][0]["text"].split("instruction). ", 1)[1])
            if n < 3:
                if n == 1:
                    name, values = "realtime_screen", {}
                else:
                    name, values = "realtime_desktop", {"action":"click","frame_id":label["frame_id"],"x":380,"y":300}
                delta = {"tool_calls": [dict(index=0, id=f"call-{n}", type="function",
                                            function=dict(name=name, arguments=json.dumps(values)))]}
                finish = "tool_calls"
            else:
                delta, finish = {"content": "已看到方块变化。"}, "stop"
            data = ("data: " + json.dumps({"choices":[{"index":0, "delta":delta, "finish_reason":finish}]})
                    + "\n\ndata: [DONE]\n\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    peer = threading.Thread(target=server.serve_forever, daemon=True)
    peer.start()
    endpoint = binding.LiveEndpoint("strata", "fixture", f"http://127.0.0.1:{server.server_port}/v1",
                                    "fixture-vision-model", "fixture-key", lambda: True)
    monkeypatch.setattr(binding, "_live", endpoint)
    registry = RuntimeTaskRegistry()
    service = Realtime(SimpleNamespace(endpoint=endpoint, active={"tide": True, "capability": "multimodal"}),
        subtitle=captions.append, main_agent_factory=lambda owner, conversation:
            RealtimeMainAgent(owner, conversation, registry))
    app = FastAPI()
    app.include_router(create_realtime_router(service, native_token=token["X-Sunday-Models"]), prefix="/api/core")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    uv = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="error"))
    core = asyncio.create_task(uv.serve(sockets=[sock]))
    id_ = "1" * 32

    async def until(predicate, *, seconds=6):
        async with asyncio.timeout(seconds):
            while not predicate():
                await asyncio.sleep(.005)
    try:
        await until(lambda: uv.started)
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{sock.getsockname()[1]}",trust_env=False) as http:
            async def send(action, *, headers=origins, **kw):
                return await http.post("/api/core/realtime", headers=headers, json=dict(action=action,id=id_,**kw))
            assert (await send("start", nativeDisplay=native)).status_code == 403
            assert (await send("start", headers={}, nativeDisplay=native)).status_code == 403
            assert (await send("start", source="opencode-go", monitor=list(bounds))).status_code == 409
            assert not copies
            opened = time.monotonic()
            assert (await send("start", headers=token, nativeDisplay=native)).status_code == 200
            await until(lambda: service.session.screen.latest() is not None)
            assert (await send("frame", seq=100, frame="corrupted",capturedAt=int(time.time()*1000))).status_code == 409
            command = "把能合并的方块凑到一起"
            said = time.monotonic()
            resp = await send("input", seq=1, text=command, speaking=True,
                              speechNode=dict(turn=0, reason="aligned_pause", offset=len(command), audio_ms=1000))
            assert resp.json()["speechReceipt"] == {"turn": 0, "offset": len(command)}
            await until(lambda: captions == ["已看到方块变化。"])
            assert [len(wire_images(r)) for r in requests] == [1, 1, 1]
            assert wire_images(requests[0]) == wire_images(requests[1]) != wire_images(requests[2])
            for request in requests:
                data = base64.b64decode(wire_images(request)[0].split(",", 1)[1])
                with Image.open(io.BytesIO(data)) as image:
                    assert image.size == (960, 640)
            assert requests[0]["messages"][-2]["content"] == command
            print("shots", snapshots, "at", [round(t-opened,3) for t in copies],
                  "wire", [round(t-opened,3) for t in arrival], "fresh",
                  [(round(t-opened,3),kw,old,new,age and round(age,3)) for t,kw,old,new,age in freshness],flush=True)
            # A slow provider/tool round can justifiably age the only sample
            # (the periodic producer is paused for this count). Inspect MAY
            # refresh an expired bitmap, but the following request must reuse
            # that inspection's exact sample rather than capture a third copy.
            assert snapshots[0] == 1 and snapshots[1] in (1,2)
            assert snapshots[2] == snapshots[1]+1
            assert freshness[2][3] == freshness[3][3]
            if snapshots[1] == 2:
                assert freshness[2][4] >= screen.MODEL_SAMPLE_AGE

            assert owner_during_model[:2] == [None, None], "read acquired control"
            assert clicks[-1][:2] == (-580,284)
            assert game_score == 4
            assert service.session.screen.latest().window.input_tick == 101
            current_tools = service.session.main_agent.tools
            before_window_move = current_tools.view_id
            state.info.y += 12  # Same HWND/PID but the window moved without keyboard input.
            accepted = await current_tools._execute(ToolCall("stale","realtime_desktop",
                dict(action="click",frame_id=before_window_move,x=380,y=300)))
            assert accepted.status == "ok" and len(clicks) == 2
            view = await current_tools.automatic_shared_message([])
            assert before_window_move not in str(view.content[0])
            assert (await send("stop")).json()["state"] == "stopped"
            assert service.session is None and current_tools._shared_current() is None
            assert await current_tools.automatic_shared_message([]) is None
            assert not service.stopping
            metrics = {"captures_by_model_round":snapshots, "edge_headless":edge is not None,
                       "first_frame_ms":round((copies[0]-opened)*1000,2),
                       "speech_to_click_ms":round((clicks[-1][2]-said)*1000,2),"final_score":game_score,
                       "model_requests_ms":[round((t-opened)*1000,2) for t in arrival],
                       "captures_ms":[round((t-opened)*1000,2) for t in copies],
                       "look_and_next_request_sample":freshness[2][3]}
            if trace := os.environ.get("SUNDAY_SINGLE_CAPTURE_TEST_TRACE"):
                from pathlib import Path
                Path(trace).write_text(json.dumps(metrics, indent=2),"utf-8")
            print(metrics)
    finally:
        await service.close()
        uv.should_exit = True
        await core
        await asyncio.to_thread(server.shutdown)
        server.server_close()
        peer.join(timeout=1)
        if browser is not None:
            await browser.close()
        if driver is not None:
            await driver.stop()


@pytest.mark.asyncio
async def test_valid_browser_jpeg_observes_only_and_bad_combined_frame_still_acknowledges_speech(monkeypatch):
    service = Realtime(SimpleNamespace())
    accepted = []
    from lamtools_core.local_models.realtime import Conversation
    from lamtools_core.local_models.realtime_agent import _RealtimeTools
    key = "4" * 32
    service.session = convo = Conversation(key, object())
    convo.main_agent = SimpleNamespace(accept=lambda *a, **kw: accepted.append((a,kw)))
    toolbox = _RealtimeTools(service, convo)
    # Compatibility accepts pixels, but binds them to neither a Windows HWND
    # nor a writable display coordinate system.
    b = io.BytesIO()
    Image.new("RGB", (48, 32), "orange").save(b,format="JPEG")
    send = lambda action, **payload: service.dispatch(dict(action=action,id=key,**payload))
    msg = await send("input", seq=1, frame="bad", capturedAt=int(time.time()*1000),
                     text="上面是什么", speaking=False,speechNode={"turn":0,"reason":"turn_end","offset":5})
    assert msg["speechReceipt"] == {"turn":0,"offset":5}
    assert accepted[0][0][1]=="上面是什么"
    assert (await toolbox.automatic_shared_message([])) is None
    await send("frame", seq=1, frame=base64.b64encode(b.getvalue()).decode(), capturedAt=int(time.time()*1000))
    frame = await toolbox.automatic_shared_message([])
    assert "frame_id" not in str(frame.content[0]) and "false" in str(frame.content[0])
    # This input has no desktop coordinate authority. Speech controls remain independent.
    assert {t["function"]["name"] for t in toolbox.model_tools()} == {"realtime_screen", "realtime_speech", "run_code"}
    assert (await toolbox._execute(ToolCall("unbound","realtime_desktop",dict(action="key",keys=["left"])))).status=="failed"
    await service.close()
