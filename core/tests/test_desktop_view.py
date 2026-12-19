from __future__ import annotations

from dataclasses import replace

import pytest

from lamtools_core.computer_use import observations, session, win32
from lamtools_core.tool import ToolCall, ToolContext
from lamtools_core.tool.default_toolbox import build_core_toolbox, core_model_tools


@pytest.fixture
def desktop(monkeypatch):
    from lamtools_core.computer_use import tools

    info = win32.WindowInfo(301, "Part 1 Explorer", "CabinetWClass", 888, -48, 20, 120, 80, 0, False, False)
    state = {"windows": [info], "front": info.hwnd, "captured": []}
    monkeypatch.setattr(win32, "foreground_window", lambda: state["front"])
    monkeypatch.setattr(win32, "list_windows", lambda: state["windows"])

    def get_window(hwnd):
        for window in state["windows"]:
            if window.hwnd == hwnd:
                return window
        raise win32.Win32Error("missing")

    def capture(hwnd):
        state["captured"].append(hwnd)
        return 120, 80, bytes([10, 20, 30, 255]) * (120 * 80)

    def forbidden(*args, **kwargs):
        pytest.fail("capture must not activate, inject, use the full desktop, or call OCR")

    monkeypatch.setattr(win32, "capture_window", capture)
    monkeypatch.setattr(win32, "window_info", get_window)
    for name in ("activate_window", "mouse_click", "capture_rect"):
        monkeypatch.setattr(win32, name, forbidden)
    monkeypatch.setattr(tools, "_run_ocr", forbidden)
    monkeypatch.setattr(observations, "_VIEWS", observations.OrderedDict())
    monkeypatch.setattr(session, "current", lambda: None)
    return state


def _call(**kwargs):
    return ToolCall("fixture-view-call", "desktop_view", kwargs)


@pytest.mark.asyncio
async def test_view_receipt_prefers_attached_pixels_but_keeps_fallback_path(tmp_path, desktop, monkeypatch):
    # user:“理论上这个流程 仅需三次模型调用 截图 标注（含工具故再次循环） 收尾（无工具）”+(截图结果本身提示原图已附，路径是备用而非必读步骤)
    scope = dict(session_id="first", work_root=tmp_path)
    view = await observations.handle_view_tool(_call(), **scope)
    assert view.model_image_data_url and view.metadata["path"] in view.content
    assert "无需再读文件或截图" in view.content
    assert view.content.index("desktop_canvas") < view.content.index(view.metadata["path"])
    assert view.metadata["view_id"] in view.content and "svg" in view.content
    assert "120 × 80" in view.content
    monkeypatch.setattr(win32, "capture_rect", lambda *args: (120, 80, bytes([4, 5, 6, 255]) * 120 * 80))
    playback = await observations.handle_view_tool(_call(), composited=True, **scope)
    assert playback.model_image_data_url and playback.metadata["path"] in playback.content
    assert "desktop_canvas" not in playback.content


@pytest.mark.asyncio
async def test_toolbox_single_capture_no_start_no_focus_and_scoped_lookup(tmp_path, desktop):
    box = build_core_toolbox(work_root=tmp_path, data_dir=tmp_path, loaded_skill_roots=[])
    tool = next(x["function"] for x in core_model_tools() if x["function"]["name"] == "desktop_view")
    assert set(tool["parameters"]["properties"]) == {"window_title", "follow_playback"}
    context = ToolContext(session_id="first", work_root=str(tmp_path))
    result = await box.execute(_call(), context)
    assert result.status == "ok", result.error
    assert desktop["captured"] == [301]
    assert result.model_image_data_url
    assert str(result.metadata["view_id"]) in result.content
    assert result.artifacts[0].metadata["file_hash"].startswith("sha256:")
    assert (tmp_path / result.metadata["path"]).is_file()
    view_id = result.metadata["view_id"]
    view = observations.lookup_view(view_id, session_id="first", work_root=tmp_path)
    assert (view.hwnd, view.pid, view.title, view.origin_x, view.origin_y) == (301, 888, "Part 1 Explorer", -48, 20)
    assert (view.image_width, view.image_height, view.scale_x, view.scale_y) == (120, 80, 1, 1)
    for sid, root in (("second", tmp_path), ("first", tmp_path / "other")):
        with pytest.raises(observations.ViewUnavailable) as e:
            observations.lookup_view(view_id, session_id=sid, work_root=root)
        assert e.value.code == "view_not_found"
    desktop["windows"][0] = replace(desktop["windows"][0], x=20)
    with pytest.raises(observations.ViewUnavailable) as e:
        observations.lookup_view(view_id, session_id="first", work_root=tmp_path)
    assert e.value.code == "view_target_changed"


@pytest.mark.asyncio
async def test_named_lookup_fails_closed_and_retakes_only_bound_foreground(tmp_path, desktop, monkeypatch):
    async def observe(**kwargs):
        return await observations.handle_view_tool(_call(**kwargs), session_id="first", work_root=tmp_path)

    async def retake(view_id):
        return await observations.refresh_view_tool(
            ToolCall("next", "desktop_subtitle", {"text": "fixture"}), view_id,
            session_id="first", work_root=tmp_path,
        )

    desktop["windows"].append(replace(desktop["windows"][0], hwnd=302, title="Second Explorer"))
    assert (await observe(window_title="Explorer")).error_code == "view_ambiguous"
    assert (await observe(window_title="No Such App")).error_code == "view_not_found"
    assert not desktop["captured"]
    result = await observe(window_title=" PART 1 EXPLORER ")
    first = result.metadata["view_id"]
    desktop["front"] = 302
    assert (await retake(first)).error_code == "view_not_foreground"
    assert desktop["captured"] == [301]
    desktop["front"] = 301
    rectangles = []
    def capture_video(*rect):
        rectangles.append(rect)
        return 120, 80, bytes([10, 20, 30, 255]) * (120 * 80)
    monkeypatch.setattr(win32, "capture_rect", capture_video)
    refreshed = await retake(first)
    assert refreshed.status == "ok" and refreshed.name == "desktop_subtitle"
    assert refreshed.metadata["view_id"] != first
    assert refreshed.model_image_data_url == result.model_image_data_url
    assert desktop["captured"] == [301] and rectangles == [(-48, 20, 120, 80)]


@pytest.mark.asyncio
async def test_expired_hang_and_unbound_context_do_not_return_a_view(tmp_path, desktop, monkeypatch):
    assert (await observations.handle_view_tool(_call(), session_id="", work_root=tmp_path)).error_code == "view_scope_unavailable"
    assert not desktop["captured"]
    result = await observations.handle_view_tool(_call(), session_id="first", work_root=tmp_path)
    view_id = result.metadata["view_id"]
    key, _, view = observations._VIEWS[view_id]
    observations._VIEWS[view_id] = (key, -1, view)
    with pytest.raises(observations.ViewUnavailable) as e:
        observations.lookup_view(view_id, session_id="first", work_root=tmp_path)
    assert e.value.code == "view_expired"
    monkeypatch.setattr(observations, "_CAPTURE_TIMEOUT", 0)
    timeout = await observations.handle_view_tool(_call(), session_id="first", work_root=tmp_path)
    assert timeout.error_code == "view_timeout"
    assert list(observations._VIEWS) == [view_id]


# user:“直接合成就行，不需要等待标注显示动画结束”+(原图加完整透明图层，禁止为了回执再看桌面)
def _layer_png(size=(120, 80), *, blank=False):
    import io
    from PIL import Image, ImageDraw
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    if not blank:
        draw = ImageDraw.Draw(image)
        draw.rectangle((15, 7, 40, 25), outline=(229, 57, 53, 255), width=3)
        draw.rectangle((47, 11, 58, 29), fill=(30, 136, 229, 128))
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


@pytest.mark.asyncio
async def test_drawn_canvas_composes_verified_original_only_no_screen_retake(tmp_path, desktop, monkeypatch):
    import base64
    import io
    from PIL import Image
    from types import SimpleNamespace
    import asyncio
    from lamtools_core.overlay import text_presets

    # capture_rect is forbidden by the fixture, and the initial PrintWindow may run only once.
    store = text_presets.DesktopText()
    monkeypatch.setattr(text_presets, "TEXT_PRESETS", store)
    monkeypatch.setattr(win32, "monitors", lambda: [SimpleNamespace(x=-48, y=0, width=160, height=100)])
    scope = dict(session_id="first", work_root=tmp_path)
    observed = await observations.handle_view_tool(_call(), **scope)
    view_id = observed.metadata["view_id"]
    args = {"view_id": view_id, "svg": "<rect x='15' y='7' width='25' height='18' stroke='#e53935' fill='none'/>"
                                     "<rect x='47' y='11' width='11' height='18' fill='#1e88e5' opacity='.5'/>"}
    job = asyncio.create_task(text_presets.handle_text_tool(ToolCall("draw", "desktop_canvas", args), **scope))
    await asyncio.sleep(0)
    canvas_id = store.snapshot()["canvas"]["id"]
    assert not store.note_layer("stale", _layer_png())
    assert not store.note_layer(canvas_id, _layer_png((80, 40)))
    assert store.note_layer(canvas_id, _layer_png())
    assert not store.note_layer(canvas_id, _layer_png(blank=True))
    result = await job
    assert result.status == "ok", result.error
    assert result.metadata["source_view_id"] == view_id and result.metadata["composited_result"]
    assert result.metadata["composition_source"] == "original_view+svg_layer"
    assert "无需再调用截图" in result.content and "view_id" not in result.metadata
    assert not result.metadata.get("paint_verified") and "实拍" not in result.content and "已显示" not in result.content
    png = base64.b64decode(result.model_image_data_url.split(",")[1])
    outputs = list(tmp_path.rglob("*drawn-*.png"))
    assert len(outputs) == 1 and outputs[0].read_bytes() == png
    assert desktop["captured"] == [301] and list(observations._VIEWS) == [view_id]
    with Image.open(io.BytesIO(png)) as delivered:
        assert delivered.size == (120, 80)
        assert delivered.getpixel((15, 8))[:3] == (229, 57, 53)
        assert delivered.getpixel((52, 19))[:3] == (30, 78, 120)
        assert delivered.getpixel((100, 79))[:3] == (30, 20, 10)


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["switch", "move", "resize", "title", "pid", "stale-file", "blank",
                                       "wrong-size", "bad-png", "superseded", "wrong-session", "wrong-root"])
async def test_canvas_composition_rejects_stale_or_unusable_layer(tmp_path, desktop, monkeypatch, scenario):
    scope = dict(session_id="same", work_root=tmp_path)
    source = await observations.handle_view_tool(_call(), **scope)
    view_id = source.metadata["view_id"]
    call = ToolCall("canvas-call", "desktop_canvas", {"view_id": view_id})
    before = set(tmp_path.rglob("*.png"))
    png = _layer_png(blank=scenario == "blank")
    if scenario == "switch":
        desktop["front"] = 302
    elif scenario in {"move", "resize", "title", "pid"}:
        change = {"move": {"x": 50}, "resize": {"height": 70}, "title": {"title": "Different"}, "pid": {"pid": 52}}
        desktop["windows"][0] = replace(desktop["windows"][0], **change[scenario])
    elif scenario == "stale-file":
        (tmp_path / source.metadata["path"]).write_bytes(_layer_png())
    elif scenario == "bad-png":
        png = png[:32]
    elif scenario == "wrong-size":
        png = _layer_png((60, 40))
    elif scenario == "wrong-session":
        scope["session_id"] = "other"
    elif scenario == "wrong-root":
        scope["work_root"] = tmp_path / "other"
    result = await observations.compose_drawn_view_tool(call, view_id, layer=png,
                                                       current=lambda: scenario != "superseded", **scope)
    assert result.status == "failed" and not result.model_image_data_url and not result.artifacts
    assert set(tmp_path.rglob("*.png")) == before
    assert desktop["captured"] == [301]
