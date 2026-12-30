from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import re
import threading
import time
import uuid

from PIL import Image, ImageChops

from lamtools_core.file_library.image_delivery import compute_sha256

from lamtools_core.tool import ToolCall, ToolResult

from . import capture, win32
from .tools import _frame_result
from lamtools_core.tool.desktop_view_spec import MAX_WINDOW_TITLE

VIEW_TTL_SECONDS = 90
_CAPTURE_TIMEOUT = 12
_COMPOSITE_PNG_BYTES = 2_500_000
_MAX_VIEWS = 128
_VALID_ID = re.compile(r"^view-[0-9a-f]{32}$")
_DESKTOP_CAPTURE = threading.Lock()
_LOCK = threading.Lock()



class ViewUnavailable(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class DesktopView:
    view_id: str
    hwnd: int
    pid: int
    title: str
    class_name: str
    origin_x: int
    origin_y: int
    screen_width: int
    screen_height: int
    image_width: int
    image_height: int
    scale_x: float
    scale_y: float
    expires_at: float
    source_path: str
    source_hash: str
    source_bytes: int


_VIEWS: OrderedDict[str, tuple[tuple[str, Path], float, DesktopView]] = OrderedDict()


def _scope(session_id: str, work_root: str | Path) -> tuple[str, Path]:
    if not isinstance(session_id, str) or not session_id.strip():
        raise ViewUnavailable("view_scope_unavailable", "没有可验证的当前会话，不能查看或引用桌面窗口。")
    return (session_id, Path(work_root).resolve())


def _identity(info: win32.WindowInfo) -> tuple:
    return (info.hwnd, info.pid, info.title, info.class_name, info.x, info.y, info.width, info.height)


def _recheck(info: win32.WindowInfo | DesktopView) -> None:
    if isinstance(info, DesktopView):
        expected = (info.hwnd, info.pid, info.title, info.class_name, info.origin_x, info.origin_y,
                    info.screen_width, info.screen_height)
    else:
        expected = _identity(info)
    try:
        current = win32.window_info(info.hwnd)
    except win32.Win32Error:
        current = None
    if current is None or current.minimized or _identity(current) != expected:
        raise ViewUnavailable("view_target_changed", "窗口已关闭、最小化、移动或变化；如仍需标注，请重新查看。")


def lookup_view(view_id: str, *, session_id: str, work_root: str | Path) -> DesktopView:
    """Resolve only a recent observation of the same session and workspace."""
    key = _scope(session_id, work_root)
    with _LOCK:
        record = _VIEWS.get(view_id) if isinstance(view_id, str) and _VALID_ID.fullmatch(view_id) else None
    if record is None or record[0] != key:
        raise ViewUnavailable("view_not_found", "当前会话中没有这次窗口观察。")
    if time.monotonic() >= record[1]:
        raise ViewUnavailable("view_expired", "这次窗口观察已过期；如仍需标注，请重新查看。")
    view = record[2]
    _recheck(view)
    return view


def _select_window(window_title: str | None) -> win32.WindowInfo:
    if window_title is None:
        hwnd = win32.foreground_window()
        if not hwnd:
            raise ViewUnavailable("view_not_found", "当前没有可查看的前台窗口。")
        info = win32.window_info(hwnd)
    else:
        requested = window_title.casefold()
        windows = win32.list_windows()
        exact = [row for row in windows if row.title.casefold() == requested]
        matches = exact or [row for row in windows if requested in row.title.casefold()]
        if not matches:
            raise ViewUnavailable("view_not_found", "没找到标题匹配的窗口。")
        if len(matches) != 1:
            raise ViewUnavailable("view_ambiguous", "标题匹配多个窗口，请提供更具体的标题。")
        info = matches[0]
    if info.minimized or info.width <= 0 or info.height <= 0 or info.pid <= 0:
        raise ViewUnavailable("view_unavailable", "目标窗口不可截图（例如窗口已最小化）。")
    return info


def _capture_view(call: ToolCall, root: Path, window_title: str | None,
                  bound: DesktopView | None = None, composited: bool = False) -> tuple[ToolResult, DesktopView]:
    if not _DESKTOP_CAPTURE.acquire(blocking=False):
        raise ViewUnavailable("view_busy", "已有窗口截图在进行，请稍后再试。")
    try:
        if bound is not None:
            _recheck(bound)
            if win32.foreground_window() != bound.hwnd:
                raise ViewUnavailable("view_not_foreground", "被绑定窗口不再处于前台，已停止再次观察。")
            info = win32.window_info(bound.hwnd)
        else:
            info = _select_window(window_title)
        if composited:
            # Video drawn by the GPU can be blank in PrintWindow. Only take a
            # compositor crop of the specifically selected, still-front window.
            if win32.foreground_window() != info.hwnd:
                raise ViewUnavailable("view_not_foreground", "视频窗口还没在前台，未捕获其他窗口。")
            raw_w, raw_h, rgba = win32.capture_rect(info.x, info.y, info.width, info.height)
        else:
            raw_w, raw_h, rgba = win32.capture_window(info.hwnd)
        _recheck(bound or info)
        if (bound or composited) and win32.foreground_window() != info.hwnd:
            raise ViewUnavailable("view_not_foreground", "取帧时被绑定窗口失去前台，已丢弃该帧。")
        if (raw_w, raw_h) != (info.width, info.height):
            raise ViewUnavailable("view_target_changed", "截图时窗口尺寸变化；如仍需查看，请重新截图。")
        image = capture.rgba_to_image(raw_w, raw_h, rgba)
        png, image_width, image_height = capture.encode_png(image)
        frame = capture.Frame(png, image_width, image_height, info.width, info.height, info.x, info.y)
        result = _frame_result(call, frame, f"view-{uuid.uuid4().hex[:12]}", root)
        view = DesktopView(
            f"view-{uuid.uuid4().hex}", info.hwnd, info.pid, info.title, info.class_name,
            info.x, info.y, info.width, info.height, image_width, image_height,
            frame.scale_x, frame.scale_y, time.time() + VIEW_TTL_SECONDS,
            result.metadata["path"], result.metadata["file_hash"], len(png),
        )
        # user:“理论上这个流程 仅需三次模型调用 截图 标注（含工具故再次循环） 收尾（无工具）”+(优先使用随结果返回的图，保留路径用于降级，不把旁白引向标注)
        draw_hint = "" if composited else (
            "如需标注，看到附图后直接调用 desktop_canvas，传入这个 view_id 和按图中像素绘制的 svg，"
            "一次画完各处标注，无需再读文件或截图。"
        )
        result.content = (
            f"窗口「{view.title}」截图随结果返回，图像尺寸 {image_width} × {image_height}。"
            f"view_id={view.view_id}（{VIEW_TTL_SECONDS} 秒内有效）。"
            f"{draw_hint}备用路径：{result.metadata['path']}。"
        )
        result.metadata.update(
            view_id=view.view_id, window_title=view.title, expires_at=view.expires_at
        )
        return result, view
    finally:
        _DESKTOP_CAPTURE.release()


def _failure(call: ToolCall, code: str, message: str) -> ToolResult:
    return ToolResult(call.id, call.name, status="failed", error=message, error_code=code)


async def handle_view_tool(call: ToolCall, *, session_id: str, work_root: str | Path,
                           composited: bool = False) -> ToolResult:
    args = call.arguments
    if not isinstance(args, dict) or args.keys() - {"window_title"}:
        return _failure(call, "view_invalid_argument", "desktop_view 只接受可选的 window_title。")
    title = args.get("window_title")
    if title is not None:
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= MAX_WINDOW_TITLE:
            return _failure(call, "view_invalid_argument", "window_title 需要一个非空窗口标题，查看前台请省略。")
        title = title.strip()
    return await _deliver(call, session_id, work_root, window_title=title, composited=composited)


async def refresh_view_tool(call: ToolCall, view_id: str, *, session_id: str, work_root: str | Path) -> ToolResult:
    """Trusted consumers only: observe the same scoped, still foreground window."""
    return await _deliver(call, session_id, work_root, bound_id=view_id, composited=True)


async def _deliver(call: ToolCall, session_id: str, work_root: str | Path, *,
                   window_title: str | None = None, bound_id: str | None = None,
                   composited: bool = False) -> ToolResult:
    try:
        scope = _scope(session_id, work_root)
        bound = lookup_view(bound_id, session_id=session_id, work_root=work_root) if bound_id is not None else None
        result, view = await asyncio.wait_for(
            asyncio.to_thread(_capture_view, call, scope[1], window_title, bound, composited), timeout=_CAPTURE_TIMEOUT
        )
    except ViewUnavailable as exc:
        return _failure(call, exc.code, str(exc))
    except TimeoutError:
        return _failure(call, "view_timeout", "目标窗口没有及时返回画面，未改用其他观察方式。")
    except (win32.Win32Error, OSError, ValueError):
        return _failure(call, "view_unavailable", "无法截图目标窗口；仍未切换窗口，未改用 OCR。")
    with _LOCK:
        _VIEWS[view.view_id] = (scope, time.monotonic() + VIEW_TTL_SECONDS, view)
        while len(_VIEWS) > _MAX_VIEWS:
            _VIEWS.popitem(last=False)
    return result


# user:“直接合成就行，不需要等待标注显示动画结束”+(只使用该会话的原图和最终透明图层；不重新读取屏幕)
def _compose_drawn_view(call: ToolCall, view_id: str, scope: tuple[str, Path],
                        layer: bytes, current: Callable[[], bool]) -> ToolResult:
    session_id, root = scope

    def checked_view() -> DesktopView:
        selected = lookup_view(view_id, session_id=session_id, work_root=root)
        if win32.foreground_window() != selected.hwnd:
            raise ViewUnavailable("view_not_foreground", "标注窗口已不在前台。")
        if not current():
            raise ViewUnavailable("canvas-view-changed", "标注已被替换或收起。")
        return selected

    view = checked_view()
    # Resolve the host-recorded artifact, never a path supplied by the model or renderer.
    path = (root / view.source_path).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ViewUnavailable("canvas-source-missing", "原窗口截图已不可用。")
    with path.open("rb") as stream:
        original = stream.read(view.source_bytes + 1)
    if compute_sha256(original) != view.source_hash:
        raise ViewUnavailable("canvas-source-changed", "原窗口截图已改变。")
    expected = (view.image_width, view.image_height)
    with Image.open(BytesIO(original), formats=("PNG",)) as source, Image.open(BytesIO(layer), formats=("PNG",)) as ink:
        if source.size != expected or ink.size != expected or ink.mode != "RGBA" or ink.is_animated:
            raise ViewUnavailable("canvas-invalid-layer", "标注图层和原窗口截图不匹配。")
        # The base is a screenshot, not an alpha mask. Some Win32 backends leave its alpha unset.
        image = source.convert("RGBA")
        image.putalpha(255)
        bounds = ink.getchannel("A").getbbox()
        if not bounds:
            raise ViewUnavailable("canvas-empty-layer", "标注图层中没有可见内容。")
        before = image.crop(bounds)
        merged = Image.alpha_composite(before, ink.crop(bounds))
        if not ImageChops.difference(before.convert("RGB"), merged.convert("RGB")).getbbox():
            raise ViewUnavailable("canvas-invisible-layer", "标注颜色和原图相同，合成后不可见。")
        image.paste(merged, bounds)
    png, width, height = capture.encode_png(image, max_width=view.image_width, max_bytes=_COMPOSITE_PNG_BYTES)
    if (width, height) != expected:
        raise ViewUnavailable("view_image_geometry_changed", "结果图超过图片预算，无法保持原截图尺寸。")
    checked_view()
    frame = capture.Frame(png, width, height, view.screen_width, view.screen_height, view.origin_x, view.origin_y)
    result = _frame_result(call, frame, f"drawn-{uuid.uuid4().hex[:12]}", root)
    result.content = (
        f"已向窗口「{view.title}」提交标注。附原截图与完整标注图层的合成图（{width} × {height}），"
        f"无需再调用截图核验。保存路径：{result.metadata['path']}。"
    )
    result.metadata.update(source_view_id=view_id, composited_result=True,
                           composition_source="original_view+svg_layer", ink_bounds=list(bounds))
    return result


async def compose_drawn_view_tool(
    call: ToolCall, view_id: str, *, session_id: str, work_root: str | Path,
    layer: bytes, current: Callable[[], bool],
) -> ToolResult:
    """Compose a bound annotation independently of the desktop animation/compositor."""
    try:
        scope = _scope(session_id, work_root)
        return await asyncio.wait_for(
            asyncio.to_thread(_compose_drawn_view, call, view_id, scope, layer, current), timeout=_CAPTURE_TIMEOUT
        )
    except ViewUnavailable as exc:
        return _failure(call, exc.code, str(exc))
    except TimeoutError:
        return _failure(call, "view_timeout", "合成结果图超时，未重新截图。")
    except (win32.Win32Error, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return _failure(call, "canvas-compose-failed", "无法合成原截图和标注图层，未重新截图。")
