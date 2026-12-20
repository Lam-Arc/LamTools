"""One read-only physical-display sampler for Windows realtime.

Only the native Sunday entry point selects the capture source. The model image
and the physical coordinate transform are immutable parts of the same sample.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import time
from collections.abc import Callable
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont, ImageStat

from ..computer_use import capture, win32

Bounds = tuple[int, int, int, int]
MAX_LONG_SIDE = 896
SAMPLE_INTERVAL = .26
# A copy already delivered more recently than this can be reused. The normal
# ticker updates faster; this short gap also avoids re-capture during HTTP setup.
MODEL_SAMPLE_AGE = .9
MAX_FRAME_AGE = 8.0


class DisplayChanged(win32.Win32Error):
    pass


@dataclass(frozen=True)
class Display:
    name: str
    bounds: Bounds

    def resolve(self) -> win32.Monitor:
        for monitor in win32.monitors():
            if monitor.id.casefold() == self.name.casefold() and rect(monitor) == self.bounds:
                return monitor
        raise DisplayChanged("The shared display moved, changed resolution, or was disconnected.")


def rect(target) -> Bounds:
    return target.x, target.y, target.width, target.height


@dataclass(frozen=True)
class Window:
    hwnd: int
    pid: int
    bounds: Bounds
    class_name: str
    input_tick: int


@dataclass(frozen=True)
class Sample:
    seq: int
    started_at: float
    captured_at: int
    display: Display
    monitor_scale: float
    width: int
    height: int
    jpeg: str
    digest: bytes
    window: Window | None
    title: str
    painted: bool

    def input_frame(self) -> capture.Frame:
        return input_frame(self.display.bounds, (self.width, self.height))


def input_frame(bounds: Bounds, dimensions: tuple[int, int] | None = None) -> capture.Frame:
    # Entire monitor, no crop. Render and native input use the same scaled
    # coordinates even while the capture worker does not have a new image.
    x, y, w, h = bounds
    return capture.Frame(b"", *(dimensions or frame_size(w, h)), w, h, x, y)


def foreground(bounds: Bounds) -> tuple[Window, win32.WindowInfo] | None:
    try:
        hwnd = win32.foreground_window()
        if not hwnd:
            return None
        info = win32.window_info(hwnd)
        x, y, w, h = bounds
        if (info.elevated or info.minimized or info.pid <= 0 or info.width <= 0 or info.height <= 0
                or not (x <= info.x + info.width // 2 < x+w and y <= info.y + info.height // 2 < y+h)):
            return None
        tick = win32.last_input_tick()
        # Do not pair the window info of A with inputs gathered after focus moved to B.
        if win32.foreground_window() != hwnd:
            return None
        return Window(hwnd, info.pid, rect(info), info.class_name, tick), info
    except win32.Win32Error:
        return None


def current_window(sample: Sample, *, tick: int | None = None) -> win32.WindowInfo | None:
    """Compare with the identity captured beside these pixels, never relabel old pixels."""
    window = sample.window
    if window is None:
        return None
    try:
        if sample.display.resolve().scale != sample.monitor_scale:
            return None
    except win32.Win32Error:
        return None
    current = foreground(sample.display.bounds)
    if current is None:
        return None
    now, info = current
    if ((now.hwnd, now.pid, now.bounds, now.class_name)
            != (window.hwnd, window.pid, window.bounds, window.class_name)
            or now.input_tick != (window.input_tick if tick is None else tick)):
        return None
    return info


def frame_size(width: int, height: int) -> tuple[int, int]:
    longest = max(width, height)
    if longest <= MAX_LONG_SIDE:
        return width, height
    # Integer rounding matches the former native monitor sampler.
    return tuple(max(1, (side * MAX_LONG_SIDE + longest // 2) // longest)
                 for side in (width, height))


# user: realtime mode automatically composites the coordinate grid on full-screen frames.
# Draw only on the model copy, at the same pixel dimensions used by the input transform.
def coordinate_grid(picture: Image.Image) -> Image.Image:
    grid = picture.convert("RGB")
    w, h = grid.size
    if min(w, h) < 100:
        return grid
    draw = ImageDraw.Draw(grid, "RGBA")
    font = ImageFont.load_default(size=12)
    step = 50 if w >= 600 else 75
    line, edge = (255, 255, 255, 92), (0, 0, 0, 37)
    ink, backing = (229, 249, 255, 219), (7, 20, 30, 140)
    for x in range(0, w - 33, step):
        if x:
            draw.line((x, 0, x, h-1), fill=edge, width=3)
            draw.line((x, 0, x, h-1), fill=line, width=1)
        label = "x" + str(x)
        draw.rectangle((x+2, 2, x+6+int(font.getlength(label)), 16), fill=backing)
        draw.text((x+4, 1), label, fill=ink, font=font)
    for y in range(step, h - 15, step):
        draw.line((0, y, w-1, y), fill=edge, width=3)
        draw.line((0, y, w-1, y), fill=line, width=1)
        label = "y" + str(y)
        draw.rectangle((2, y+2, 6+int(font.getlength(label)), y+16), fill=backing)
        draw.text((4, y+1), label, fill=ink, font=font)
    return grid


def painted_window(picture: Image.Image, monitor: Bounds, window: Bounds) -> bool:
    ox, oy, sw, sh = monitor
    x, y, ww, wh = window
    left, top = max(ox, x), max(oy, y)
    right, bottom = min(ox+sw, x+ww), min(oy+sh, y+wh)
    if min(right-left, bottom-top) < 80:
        return False
    pw, ph = picture.size
    bounds = (round((left-ox)*pw/sw), round((top-oy)*ph/sh),
              round((right-ox)*pw/sw), round((bottom-oy)*ph/sh))
    region = picture.crop(bounds).convert("L")
    w, h = region.size
    if min(w, h) < 2:
        return False
    region = region.crop((w//16, h//12, w-w//16, h-h//12)).resize((72, 48))
    tiles = (region.crop((x, y, x+24, y+16)) for x in (0, 24, 48) for y in (0, 16, 32))
    return sum(ImageStat.Stat(tile).stddev[0] > 5 for tile in tiles) >= 2


def capture_display(display: Display, seq: int, previous: Sample | None) -> Sample:
    source = display.resolve()
    width, height = frame_size(source.width, source.height)
    started_at = time.monotonic()
    before = foreground(display.bounds)
    raw = win32.sample_physical_display(source, width, height)
    captured_at = time.time_ns() // 1_000_000
    after = foreground(display.bounds)
    if display.resolve().scale != source.scale:
        raise DisplayChanged("The shared display DPI changed during capture.")
    # A focus/input change during the copy leaves useful read-only pixels,
    # but none of their coordinates are assigned to the new window.
    window, title = None, ""
    if before and after and before[0] == after[0]:
        window, title = before[0], after[1].title[:120]
    digest = hashlib.sha256(raw).digest()
    same_pixels = bool(previous and (width, height, digest) == (previous.width, previous.height, previous.digest))
    if same_pixels and previous and (window and window.bounds) == (previous.window and previous.window.bounds):
        jpeg, painted = previous.jpeg, previous.painted
    else:
        picture = capture.rgba_to_image(width, height, raw)
        painted = bool(window and painted_window(picture, display.bounds, window.bounds))
        if same_pixels and previous:
            jpeg = previous.jpeg
        else:
            buffer = io.BytesIO()
            coordinate_grid(picture).save(buffer, format="JPEG", quality=79)
            jpeg = base64.b64encode(buffer.getvalue()).decode("ascii")
    return Sample(seq, started_at, captured_at, display, source.scale, width, height, jpeg, digest, window, title, painted)


class NativeScreen:
    def __init__(self, display: Display, live: Callable[[], bool], accepted: Callable[[Sample], None]):
        self.display = display
        self._live = live
        self._accepted = accepted
        self._sample: Sample | None = None
        self._job: asyncio.Task | None = None
        self._seq = 0
        self.closed = False
        self.disconnected = False

    def latest(self, *, max_age: float = MAX_FRAME_AGE, after: float = 0.0) -> Sample | None:
        sample = self._sample
        if (not self.closed and not self.disconnected and self._live() and sample is not None
                and sample.started_at >= after and time.monotonic() - sample.started_at <= max_age):
            return sample
        return None

    async def _capture(self) -> Sample | None:
        try:
            self._seq += 1
            old = self._sample
            result = await asyncio.to_thread(capture_display, self.display, self._seq, old)
        except DisplayChanged:
            self._sample = None
            self.disconnected = True
            return None
        except (win32.Win32Error, ValueError, OSError):
            self._sample = None
            return None
        if self.closed or not self._live():
            return None
        self._sample = result
        self._accepted(result)
        return result

    async def fresh(self, *, after: float = 0.0, max_age: float = MODEL_SAMPLE_AGE) -> Sample | None:
        # Model request, on-demand look, and ticker share a single in-flight copy.
        # Joining a capture started before an action cannot serve as its receipt.
        for _ in range(2):
            if self.closed or self.disconnected or not self._live():
                return None
            if sample := self.latest(after=after, max_age=max_age):
                return sample
            job = self._job
            if job is None or job.done():
                job = self._job = asyncio.create_task(self._capture())
            result = await asyncio.shield(job)
            if result is None:
                return None
            if result.started_at >= after:
                return self.latest(after=after)
        return None

    async def pump(self) -> None:
        while not self.closed and not self.disconnected and self._live():
            await self.fresh(max_age=SAMPLE_INTERVAL * .7)
            await asyncio.sleep(SAMPLE_INTERVAL)

    def stop(self) -> None:
        self.closed = True
        self._sample = None
        if self._job and not self._job.done():
            self._job.cancel()
