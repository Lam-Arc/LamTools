import asyncio
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from lamtools_core.computer_use import observations, win32
from lamtools_core.http.routes import create_core_router
from lamtools_core.overlay import playback, text_presets
from lamtools_core.overlay.canvas import parse_svg
from lamtools_core.overlay.view_projection import ViewProjection
from lamtools_core.tool import ToolCall, ToolResult


def subject(monkeypatch):
    view = SimpleNamespace(hwnd=14, pid=90, title="Paper", origin_x=-1800, origin_y=44,
                           screen_width=1800, screen_height=950, image_width=1200, image_height=633)
    window = SimpleNamespace(hwnd=14, pid=90, title="Paper", x=-1800, y=44,
                             width=1800, height=950, minimized=False)
    focus = [14]
    monkeypatch.setattr(win32, "window_info", lambda hwnd: window)
    monkeypatch.setattr(win32, "foreground_window", lambda: focus[0])
    monkeypatch.setattr(win32, "monitors", lambda: [SimpleNamespace(x=-1920,y=0,width=1920,height=1080)])
    return view, window, focus


def _layer():
    from io import BytesIO
    from PIL import Image
    png = BytesIO()
    Image.new("RGBA", (1200, 633), (11, 34, 231, 191)).save(png, format="PNG")
    return png.getvalue()


def test_observed_window_geometry_and_invalidation(monkeypatch):
    view, window, focus = subject(monkeypatch)
    projection = ViewProjection.from_view(view)
    assert projection.surface() == {"monitor": {"x": -1920, "y": 0, "width": 1920, "height": 1080},
                                   "left": 120/1920, "top": 44/1080,
                                   "width": 1800/1920, "height": 950/1080,
                                   "image_width": 1200, "image_height": 633}
    shape = "<svg viewBox='0 0 1200 633'><circle cx='1150' cy='400' r='30'/></svg>"
    assert parse_svg(shape, image_size=(1200,633))[0]["attrs"]["cx"] == "1150"
    with pytest.raises(ValueError, match="1000 600"):
        parse_svg(shape)  # Free canvas keeps its original coordinates.
    store = text_presets.DesktopText()
    obj = store.canvas(shape, projection=projection)
    assert not store.note_layer("not-the-current-id", _layer())
    assert store.note_layer(obj["canvas_id"], _layer())
    assert store.wait_layer(obj["canvas_id"], 0)
    window.x += 5
    assert not store.wait_layer(obj["canvas_id"], 0)
    assert store.snapshot()["canvas"] is None
    focus[0] = 22
    with pytest.raises(ValueError, match="移动"):
        ViewProjection.from_view(view)


@pytest.mark.asyncio
async def test_rendered_layer_requests_one_scoped_composited_image(monkeypatch, tmp_path):
    view, _, _ = subject(monkeypatch)
    store = text_presets.DesktopText()
    monkeypatch.setattr(text_presets, "TEXT_PRESETS", store)
    monkeypatch.setattr(observations, "lookup_view", lambda token, **scope: view)
    called = []
    async def take_proof(call, token, **scope):
        assert scope.pop("current")() and scope.pop("layer") == _layer()
        called.append((token, scope))
        return ToolResult(call.id, call.name, status="ok", content="原图合成图", model_image_data_url="data:image/png;base64,synthetic",
                          metadata={"composited_result": True, "source_view_id": token})
    monkeypatch.setattr(observations, "compose_drawn_view_tool", take_proof)
    args = {"view_id": "x", "svg": "<ellipse cx='500' cy='340' rx='50' ry='60'/>"}
    task = asyncio.create_task(text_presets.handle_text_tool(ToolCall("d", "desktop_canvas", args),
                                                            session_id="ours", work_root=tmp_path))
    await asyncio.sleep(.03)
    assert not called
    published = store.snapshot()["canvas"]
    assert store.note_layer(published["id"], _layer())
    reply = await task
    assert called == [("x", {"session_id": "ours", "work_root": tmp_path})]
    assert reply.status == "ok" and reply.metadata["composited_result"]
    assert reply.content == "原图合成图" and "view_id" not in reply.metadata


@pytest.mark.asyncio
async def test_three_captions_two_following_frames_one_scope(monkeypatch, tmp_path):
    view, _, foreground = subject(monkeypatch)
    monkeypatch.setattr(playback, "MIN_BETWEEN_OBSERVATIONS", 0)
    monkeypatch.setattr(observations, "lookup_view", lambda token, **scope: view)
    refreshed=[]
    async def next_frame(call, token, **scope):
        refreshed.append((token, scope))
        return ToolResult(call.id, call.name, status="ok", content="新画面",
                          metadata={"view_id": token + "-next", "model_image_data_url": "data:image/png;base64,synthetic"})
    monkeypatch.setattr(observations, "refresh_view_tool", next_frame)
    scene = playback.start_follow("v", session_id="ours", work_root=tmp_path)
    displayed=[]
    def display(text):
        displayed.append(text)
        return {"pages": 1}
    async def caption(t, who="ours"):
        return await playback.caption_and_follow(ToolCall(t, "desktop_subtitle", {"text":t, "follow_id":scene.key}),
                                                 session_id=who, work_root=tmp_path, display=display)
    assert (await caption("错范围", "other")).status == "failed"
    for i,text in enumerate(("第一幅画面", "下一幅画面", "第三幅画面")):
        r = await caption(text)
        assert r.status == "ok" and r.metadata["captions_remaining"] == 2-i
    assert len(refreshed) == 2 and refreshed[1][0] == "v-next"
    assert displayed == ["第一幅画面", "下一幅画面", "第三幅画面"]
    assert (await caption("不再跟播")).status == "failed"
    scene = playback.start_follow("v2", session_id="ours", work_root=tmp_path)
    foreground[0] = 42
    assert (await caption("不能在别的窗上画字")).status == "failed"
    assert len(displayed) == 3


def test_layer_and_interactive_are_loopback_only(monkeypatch):
    app = FastAPI(); app.include_router(create_core_router(), prefix="/api/core")
    local = TestClient(app, client=("127.0.0.1", 55123))
    remote = TestClient(app, client=("192.0.2.7", 55123))
    view, _, _ = subject(monkeypatch)
    store = text_presets.DesktopText()
    monkeypatch.setattr(text_presets, "TEXT_PRESETS", store)
    item = store.canvas("<circle cx='100' cy='100' r='20'/>", projection=ViewProjection.from_view(view))
    p = "/api/core/overlay/presets/layer/" + item["canvas_id"]
    headers = {"Content-Type": "image/png"}
    assert remote.post(p, content=_layer(), headers=headers).status_code == 403
    assert local.post(p, json={"id": "x", "picture": "foreign"}).status_code == 400
    assert local.post(p, content=b"x" * (text_presets.MAX_LAYER_BYTES + 1), headers=headers).status_code == 413
    assert local.post(p, content=b"not a png", headers=headers).json() == {"accepted": False}
    assert local.post(p, content=_layer(), headers=headers).json() == {"accepted": True}
    assert local.post(p, content=_layer(), headers=headers).json() == {"accepted": False}
    assert store.wait_layer(item["canvas_id"], 0) == _layer()
    assert "layer" not in local.get("/api/core/overlay/presets").json()["canvas"]
    assert remote.get("/api/core/overlay/interactive").status_code == 403
    assert local.get("/api/core/overlay/interactive").json() == {"interactive": None}
