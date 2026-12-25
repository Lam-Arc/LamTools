import asyncio
import io
import threading
import time

import pytest
from PIL import Image

from lamtools_core.local_models import realtime_capture as capture
from lamtools_core.local_models import realtime_desktop as desktop

DISPLAY = capture.Display("DISPLAY-B", (-2560, -180, 2560, 1440))


def test_native_capture_keeps_physical_resolution_when_explicitly_enabled():
    import base64
    import os
    if not os.environ.get("SUNDAY_QA_NATIVE_DISPLAY_CAPTURE") or not capture.win32.IS_WINDOWS:
        pytest.skip("Opt-in real Windows display capture; no image is saved")
    for monitor in capture.win32.monitors():
        sample = capture.capture_display(capture.Display(monitor.id, capture.rect(monitor)), 1, None)
        with Image.open(io.BytesIO(base64.b64decode(sample.jpeg))) as picture:
            assert picture.size == (monitor.width, monitor.height)



def test_full_screen_mapping_handles_physical_offset_effective_dpi_and_landscape(monkeypatch, fake_native_monitor):
    import base64
    state = fake_native_monitor(DISPLAY)
    got = capture.capture_display(DISPLAY, 1, None)
    assert (got.width, got.height, got.monitor_scale) == (2560, 1440, 1.5)
    assert got.display.bounds == (-2560, -180, 2560, 1440)
    assert (got.window.hwnd, got.window.pid, got.window.input_tick) == (42, 19, 100)
    assert capture.current_window(got) is state.info
    frame = got.input_frame()
    assert frame.to_screen(0, 0) == (-2560, -180)
    assert frame.to_screen(1280, 720) == (-1280, 540)
    assert frame.to_screen(2559, 1439) == (-1, 1259)
    assert capture.frame_size(1200, 1920) == (1200, 1920)
    assert capture.frame_size(1920, 1080) == (1920, 1080)
    assert capture.frame_size(3840, 2160) == (3840, 2160)
    assert capture.frame_size(800, 600) == (800, 600)
    with Image.open(io.BytesIO(base64.b64decode(got.jpeg))) as picture:
        assert picture.size == (2560, 1440)
        assert abs(picture.getpixel((500, 278))[0] - picture.getpixel((506, 278))[0]) > 10
    state.monitor.scale = 2
    assert capture.current_window(got) is None
    state.monitor.scale = 1.5
    state.info.x += 20
    assert capture.current_window(got) is None
    assert state.copies == 1  # All checks above were metadata, not another image.


@pytest.mark.parametrize("change", ["window", "input", "position", "out_of_monitor"])
def test_window_changes_during_pixels_only_allow_reading_that_image(monkeypatch, change, fake_native_monitor):
    state = fake_native_monitor(DISPLAY)
    real = capture.win32.sample_physical_display
    def changing(*args):
        raw = real(*args)
        if change == "window":
            state.info.hwnd += 1
        elif change == "input":
            state.tick += 1
        elif change == "position":
            state.info.y += 20
        else:
            state.info.x = 20
        return raw
    monkeypatch.setattr(capture.win32, "sample_physical_display", changing)
    frame = capture.capture_display(DISPLAY, 1, None)
    assert frame.jpeg and frame.window is None
    assert desktop.NativeDesktop.sample_view(frame) is None
    assert state.copies == 1


def test_same_bounds_replacement_or_changed_geometry_is_not_the_same_monitor(monkeypatch, fake_native_monitor):
    state = fake_native_monitor(DISPLAY)
    raw = capture.win32.sample_physical_display
    def swapped(*args):
        result = raw(*args)
        state.monitor.id = "DISPLAY-X"
        return result
    monkeypatch.setattr(capture.win32, "sample_physical_display", swapped)
    with pytest.raises(capture.DisplayChanged):
        capture.capture_display(DISPLAY, 1, None)
    assert state.copies == 1


@pytest.mark.asyncio
async def test_parallel_readers_and_explicit_inspection_reuse_native_sample(monkeypatch, fake_native_monitor):
    state = fake_native_monitor(DISPLAY)
    copy = capture.win32.sample_physical_display
    start, release = threading.Event(), threading.Event()
    def wait(*args):
        start.set()
        assert release.wait(3)
        return copy(*args)
    monkeypatch.setattr(capture.win32, "sample_physical_display", wait)
    updates = []
    source = capture.NativeScreen(DISPLAY, lambda: True, updates.append)
    first = asyncio.create_task(source.fresh())
    try:
        assert await asyncio.to_thread(start.wait, 2)
        second = asyncio.create_task(source.fresh())
        release.set()
        old, joined = await asyncio.gather(first, second)
        assert old is joined and updates == [old] and state.copies == 1
        adapter = desktop.NativeDesktop(DISPLAY.bounds, source)
        monkeypatch.setattr(adapter, "_accessibility", lambda info, **kwargs: ((("e1", "Visible label"),), None, False, (), 0))
        view = desktop.NativeDesktop.sample_view(old)
        enriched = await adapter.inspect_observation(view, lambda: True)
        assert enriched.sample is old and enriched.jpeg == old.jpeg and enriched.controls == (("e1", "Visible label"),)
        assert adapter.owner is None
        assert state.copies == 1 and await source.fresh() is old
        state.color = (19, 160, 23)
        state.tick += 1
        newest = await source.fresh(after=time.monotonic())
        assert (newest.seq, state.copies) == (2, 2) and newest.jpeg != old.jpeg
        with pytest.raises(desktop.DesktopStopped) as old_structure:
            await adapter.inspect_observation(view, lambda: True)
        assert old_structure.value.reason == "capture_target_changed"
    finally:
        release.set()
        source.stop()


@pytest.mark.asyncio
async def test_discard_pending_pixels_after_end(monkeypatch, fake_native_monitor):
    fake_native_monitor(DISPLAY)
    begin, release = threading.Event(), threading.Event()
    original = capture.win32.sample_physical_display
    def wait(*args):
        begin.set()
        assert release.wait(3)
        return original(*args)
    monkeypatch.setattr(capture.win32, "sample_physical_display", wait)
    accepted = []
    source = capture.NativeScreen(DISPLAY, lambda: True, accepted.append)
    foreground = asyncio.create_task(source.fresh())
    try:
        assert await asyncio.to_thread(begin.wait, 2)
        source.stop()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await foreground
        assert not accepted and source.latest() is None and await source.fresh() is None
    finally:
        release.set()
        source.stop()
