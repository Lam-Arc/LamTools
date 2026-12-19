"""Keep a passive drawing aligned to one observed window on one monitor."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ViewProjection:
    hwnd: int
    pid: int
    title: str
    window: tuple[int, int, int, int]
    monitor: tuple[int, int, int, int]
    image: tuple[int, int]

    @classmethod
    def from_view(cls, view, *, desktop=None) -> "ViewProjection":
        if desktop is None:
            from lamtools_core.computer_use import win32 as desktop
        if not view.hwnd:
            raise ValueError("精确圈画需要窗口截图。请用 desktop_view 指定要圈画的窗口。")
        window = (view.origin_x, view.origin_y, view.screen_width, view.screen_height)
        x, y, width, height = window
        image = (view.image_width, view.image_height)
        if any(not isinstance(n, int) or n <= 0 or n > 10000 for n in image):
            raise ValueError("截图没有有效的像素尺寸，请重新看一次窗口。")
        if width <= 0 or height <= 0:
            raise ValueError("观测窗口没有可绘区域。")
        for monitor in desktop.monitors():
            mx, my, mw, mh = monitor.x, monitor.y, monitor.width, monitor.height
            if mx <= x and my <= y and x + width <= mx + mw and y + height <= my + mh:
                result = cls(view.hwnd, view.pid, view.title, window, (mx, my, mw, mh), image)
                if result.visible(desktop=desktop):
                    return result
                raise ValueError("截图对应的窗口已移动、切换或失去前台。请让该窗口可见，再取一张图。")
        raise ValueError("观测窗口跨屏或部分不在屏幕内，无法可靠对齐。请先把窗口放进一块屏幕。")

    def visible(self, *, desktop=None) -> bool:
        if desktop is None:
            from lamtools_core.computer_use import win32 as desktop
        try:
            if desktop.foreground_window() != self.hwnd:
                return False
            current = desktop.window_info(self.hwnd)
            return (current.pid, current.title, current.x, current.y, current.width, current.height, current.minimized) == (
                self.pid, self.title, *self.window, False,
            )
        except (OSError, RuntimeError, ValueError):
            return False

    def surface(self) -> dict:
        x, y, w, h = self.window
        mx, my, mw, mh = self.monitor
        return {
            "monitor": {"x": mx, "y": my, "width": mw, "height": mh},
            "left": (x - mx) / mw, "top": (y - my) / mh,
            "width": w / mw, "height": h / mh,
            "image_width": self.image[0], "image_height": self.image[1],
        }
