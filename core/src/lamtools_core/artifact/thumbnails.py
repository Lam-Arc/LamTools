"""成果缩略图：把原图/原视频压成一枚几十 KB 的封面。

user:“桌面端出字卡卡的…手机端早就出现了回复桌面端还在一个字一个字出现”
+(资料库整面墙原来把每一份原图、每一段原视频都整份搬进渲染进程做封面，
600 MB 媒体从机械盘读出来，直接拖住整条事件通道；改成服务端出小图后，
界面只取几十 KB，原始媒体不再跨进程搬动)。
"""

from __future__ import annotations

import asyncio
import io
import logging
import shutil
import subprocess
from collections import OrderedDict
from pathlib import Path
from threading import Lock

_logger = logging.getLogger(__name__)

#: 封面最长边；卡片墙一格的显示尺寸远小于这个数。
THUMB_MAX_EDGE = 320
#: 进程内缓存上限：按字节淘汰最久未用的封面，避免长会话把内存撑大。
_THUMB_CACHE_BYTES = 64 * 1024 * 1024
#: SVG 本身是矢量且通常很小，超过这个体积就不当封面直接放弃。
_SVG_MAX_BYTES = 128 * 1024
#: 解码前的体积上限：再大的位图不适合为了封面整份读进内存。
_IMAGE_MAX_BYTES = 64 * 1024 * 1024

_cache: "OrderedDict[str, tuple[str, bytes]]" = OrderedDict()
_cache_bytes = 0
_cache_lock = Lock()
_inflight: dict[tuple[asyncio.AbstractEventLoop, str], asyncio.Task[tuple[str, bytes] | None]] = {}


def _cache_key(source: Path, mtime_ns: int, size: int, edge: int) -> str:
    return f"{source}\x00{mtime_ns}\x00{size}\x00{edge}"


def _cache_get(key: str) -> tuple[str, bytes] | None:
    with _cache_lock:
        cached = _cache.get(key)
        if cached is None:
            return None
        _cache.move_to_end(key)
        return cached


def _cache_put(key: str, value: tuple[str, bytes]) -> None:
    global _cache_bytes
    with _cache_lock:
        previous = _cache.pop(key, None)
        if previous is not None:
            _cache_bytes -= len(previous[1])
        _cache[key] = value
        _cache_bytes += len(value[1])
        while _cache_bytes > _THUMB_CACHE_BYTES and len(_cache) > 1:
            _, (_, dropped) = _cache.popitem(last=False)
            _cache_bytes -= len(dropped)


def _render_image(source: Path, edge: int) -> tuple[str, bytes] | None:
    from PIL import Image, ImageOps

    try:
        with Image.open(source) as image:
            image = ImageOps.exif_transpose(image)
            if image.mode not in ("RGB", "RGBA"):
                image = image.convert("RGBA")
            image.thumbnail((edge, edge))
            buffer = io.BytesIO()
            if image.mode == "RGBA":
                # JPEG 没有透明通道；铺白底，避免截图类成果变成黑块。
                canvas = Image.new("RGB", image.size, (255, 255, 255))
                canvas.paste(image, mask=image.split()[-1])
                canvas.save(buffer, format="JPEG", quality=82, optimize=True)
            else:
                image.save(buffer, format="JPEG", quality=82, optimize=True)
            return "image/jpeg", buffer.getvalue()
    except Exception:  # noqa: BLE001 - 单张图解不开不影响整面墙
        _logger.debug("artifact thumbnail decode failed: %s", source, exc_info=True)
        return None


def _render_video(source: Path, edge: int) -> tuple[str, bytes] | None:
    """取视频首帧。机器上没有 ffmpeg 就放弃，界面退回自绘封面。"""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    command = [
        ffmpeg,
        "-v", "error",
        "-ss", "0",
        "-i", str(source),
        "-frames:v", "1",
        "-vf", f"scale={edge}:{edge}:force_original_aspect_ratio=decrease",
        "-f", "image2pipe",
        "-vcodec", "mjpeg",
        "pipe:1",
    ]
    try:
        completed = subprocess.run(command, capture_output=True, timeout=20, check=False)
    except (OSError, subprocess.SubprocessError):
        _logger.debug("artifact thumbnail ffmpeg failed: %s", source, exc_info=True)
        return None
    if completed.returncode != 0 or not completed.stdout:
        return None
    return "image/jpeg", completed.stdout


def _render(source: Path, mime_type: str, edge: int) -> tuple[str, bytes] | None:
    mime = (mime_type or "").lower()
    suffix = source.suffix.lower()
    if mime == "image/svg+xml" or suffix == ".svg":
        try:
            if source.stat().st_size > _SVG_MAX_BYTES:
                return None
            return "image/svg+xml", source.read_bytes()
        except OSError:
            return None
    if mime.startswith("video/"):
        return _render_video(source, edge)
    if mime.startswith("image/") or suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}:
        return _render_image(source, edge)
    return None


async def build_thumbnail(
    source: Path | None,
    *,
    mime_type: str = "",
    edge: int = THUMB_MAX_EDGE,
) -> tuple[str, bytes] | None:
    """生成（或复用）一枚封面。解码与读盘都在线程里，不占事件循环。"""
    if source is None:
        return None
    edge = max(64, min(512, int(edge)))
    try:
        info = source.stat()
    except OSError:
        return None
    if not source.is_file():
        return None
    # 超大图解码会吃掉大块内存；这种文件退回自绘封面，不为一张卡片冒风险。
    if (mime_type or "").lower().startswith("image/") and info.st_size > _IMAGE_MAX_BYTES:
        return None
    key = _cache_key(source, info.st_mtime_ns, info.st_size, edge)
    cached = _cache_get(key)
    if cached is not None:
        return cached
    # Several views can request the same uncached thumbnail concurrently.
    # Share the decode, but let an individual HTTP request cancel independently.
    flight_key = (asyncio.get_running_loop(), key)
    task = _inflight.get(flight_key)
    if task is None:
        async def render_and_cache() -> tuple[str, bytes] | None:
            rendered = await asyncio.to_thread(_render, source, mime_type, edge)
            if rendered is not None:
                _cache_put(key, rendered)
            return rendered

        task = asyncio.create_task(render_and_cache())
        _inflight[flight_key] = task

        def release(done: asyncio.Task) -> None:
            if _inflight.get(flight_key) is done:
                _inflight.pop(flight_key, None)
            if not done.cancelled():
                done.exception()

        task.add_done_callback(release)
    return await asyncio.shield(task)


def clear_thumbnail_cache() -> None:
    """测试或换库时清空进程内封面缓存。"""
    global _cache_bytes
    with _cache_lock:
        _cache.clear()
        _cache_bytes = 0
