from __future__ import annotations

import ctypes
from pathlib import Path
from types import SimpleNamespace

import pytest

from lamtools_core.computer_use import session, tools, window_highlight
from lamtools_core.tool import ToolCall


def test_native_outline_geometry_keeps_negative_monitor_coordinates_and_scales_pixels():
    p = window_highlight.placement((-1912,-1032,-1280,-674),144,8)
    assert p == window_highlight.Placement(-1915,-1035,638,364,3,12)
    assert window_highlight.placement((1,5,1,10),96) is None
    assert window_highlight.placement((1,5,10,10),0) is None


@pytest.mark.parametrize("preference,style,maximized,tiled,custom,expected", [
    (0,0x00CF0000,False,False,False,8),  # system-managed normal window
    (0,0x80000000,False,False,False,0),  # frameless unknown visual geometry
    (1,0x00CF0000,False,False,False,0),  # explicitly square
    (2,0,False,False,False,8),
    (3,0,False,False,False,4),
    (None,0x00CF0000,False,False,False,0),  # no Windows 11 DWM preference support
    (2,0,True,False,False,0),
    (2,0,False,True,False,0),
    (2,0,False,False,True,0),  # explicit region/layered silhouette is unknown here
])
def test_corner_policy_respects_real_window_style(preference,style,maximized,tiled,custom,expected):
    assert window_highlight._corner_size(preference,style,maximized=maximized,
                                         tiled=tiled,custom_shape=custom) == expected


def test_tiled_window_uses_monitor_work_area_and_physical_coordinates():
    area = (-1920,-1080,0,-48)
    assert window_highlight._tiles_area((-1920,-1080,-960,-48),area,144)
    assert window_highlight._tiles_area((-960,-1080,0,-564),area,144)
    assert not window_highlight._tiles_area((-1920,-1080,-1140,-610),area,144)


@pytest.mark.parametrize("dpi", [96, 120, 144, 192])
def test_g2_corner_bitmap_is_symmetric_solid_on_rails_and_antialiased_at_g2_corner(dpi):
    rect = (-800, 10, -550, 169)
    square = window_highlight.placement(rect,dpi,0)
    rounded = window_highlight.placement(rect,dpi,8)
    assert square is not None and rounded is not None
    assert square.corner == 0 and rounded.corner == round(8*dpi/96)
    buffers = {}
    for mode, p in (("rounded",rounded),("square",square)):
        pixels = ctypes.create_string_buffer(4*p.width*p.height)
        window_highlight._paint_pixels(ctypes.addressof(pixels),p.width,p.height,p.stroke,p.corner)
        colors = pixels.raw
        rows = [colors[i:i+4*p.width:4] for i in range(3,len(colors),4*p.width)]
        assert rows == rows[::-1]
        assert all(row == row[::-1] for row in rows)
        assert rows[0][p.width//2] == window_highlight.OPACITY
        assert rows[p.stroke][p.width//2] == 0
        assert rows[p.height//2][p.width//2] == 0
        for a, r, g, b in zip(colors[3::4],colors[2::4],colors[1::4],colors[0::4]):
            if 0 < a < window_highlight.OPACITY:
                assert abs(r-a*window_highlight.COLOR_RGB[0]/255) < 1
                assert abs(g-a*window_highlight.COLOR_RGB[1]/255) < 1
                assert abs(b-a*window_highlight.COLOR_RGB[2]/255) < 1
        buffers[mode] = rows
    assert buffers["square"][0][0] == window_highlight.OPACITY
    assert buffers["rounded"][0][0] == 0
    assert any(0 < a < window_highlight.OPACITY for row in buffers["rounded"] for a in row)
    assert not any(0 < a < window_highlight.OPACITY for row in buffers["square"] for a in row)


@pytest.mark.parametrize("presentation", ["capsule", "cursor-only"])
def test_highlight_uses_only_the_active_sessions_explicit_target(monkeypatch, presentation):
    monkeypatch.setattr(session,"_current",None)
    monkeypatch.setattr(window_highlight,"identify",lambda hwnd: window_highlight.Target(hwnd,5,7) if hwnd else None)
    wakes = []
    monkeypatch.setattr(window_highlight,"wake",lambda read: wakes.append(read()))
    active = (session.start_realtime("fixture", authority=lambda: True)
              if presentation=="cursor-only" else session.start("fixture"))
    assert session._current_outline() is None and not active.window_scoped_presentation()
    active.present_target(45)
    assert active.window_scoped_presentation()
    assert session._current_outline() == window_highlight.Target(45,5,7)
    assert active.target_window == 0  # The presentation cannot affect routing.
    active.present_target(45)
    assert len(wakes)==1
    active.pause("fixture")
    assert session._current_outline() is None and active.window_scoped_presentation()
    active.resume()
    assert session._current_outline().hwnd==45
    active.note_frame(SimpleNamespace(window_id=0))
    assert bool(session._current_outline()) == (presentation=="cursor-only" and active._realtime_authority is not None)
    active.present_target(58)
    active.stop()
    assert session._current_outline() is None and not active.window_scoped_presentation()


@pytest.mark.asyncio
async def test_dispatch_scope_comes_from_receipt_only_for_a_window_action(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(session,"_current",None)
    monkeypatch.setattr(window_highlight,"identify",lambda hwnd: window_highlight.Target(hwnd,5,7) if hwnd else None)
    monkeypatch.setattr(window_highlight,"wake",lambda _read: None)
    monkeypatch.setattr(tools,"_click",lambda args,_active:
        tools.InputReceipt("accessibility","dispatched",int(args.get("window_id",93)),0,"fixture"))
    active = session.start("fixture")
    response = await tools.handle(ToolCall("test","computer_use",{"action":"click","window_id":61}),work_root=tmp_path)
    assert response.status=="ok" and response.metadata["input_receipt"]["window_id"]==61
    assert session._current_outline().hwnd==61
    assert "window_scoped" not in response.metadata
    assert active.target_window==0
    response = await tools.handle(ToolCall("test","computer_use",{"action":"click"}),work_root=tmp_path)
    assert response.status=="ok" and response.metadata["input_receipt"]["window_id"]==93
    assert session._current_outline() is None and not active.window_scoped_presentation()
