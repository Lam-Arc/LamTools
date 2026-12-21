"""Compatibility for inline images on the OpenCode Go DeepSeek Flash chat route.

Work on wire-bound copies only. Never resolve a path or fetch a remote URL.
"""

# user:“然后在主线继续开发”+(只兼容请求内图片，不读取本地路径，不下载链接，不覆盖原图。)
from __future__ import annotations

import base64
import binascii
import io
import struct
from collections.abc import Sequence
from typing import Any

from PIL import Image, ImageOps

_WIRE_MIME = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}
_MAX_IMAGE_BYTES = 24 * 1024 * 1024
_MAX_IMAGE_PIXELS = 24_000_000
_MAX_REWRITTEN_CHARS = 48 * 1024 * 1024
# Use in-process raster decoders only. In particular, never dispatch EPS
# or other source formats that could launch an external renderer.
Image.init()
_RASTER_FORMATS = tuple(fmt for fmt in (
    "PNG", "JPEG", "WEBP", "BMP", "GIF", "AVIF", "TIFF", "ICO",
    "JPEG2000", "PCX", "TGA", "PPM", "QOI",
) if fmt in Image.OPEN)
_PNG_MODES = {"1", "L", "LA", "P", "RGB", "RGBA", "I;16", "I;16B", "I;16L"}


class _ImageProblem(ValueError):
    """Only fixed, non-sensitive reasons cross this exception boundary."""


class _CappedBuffer(io.BytesIO):
    def __init__(self, limit: int) -> None:
        super().__init__()
        self.limit = limit

    def write(self, data: bytes) -> int:
        if self.tell() + len(data) > self.limit:
            raise _ImageProblem("转换后的图片超过可发送大小")
        return super().write(data)


def _normalize_inline(url: str, output_limit: int) -> tuple[str, int]:
    # Bound the header and encoded bytes before slicing or decoding a large body.
    comma = url.find(",", 5, 256)
    if comma < 0 or url[5:comma].rsplit(";", 1)[-1].casefold() != "base64":
        raise _ImageProblem("图片不是有效的内嵌 base64 数据")
    body_size = len(url) - comma - 1
    if not body_size:
        raise _ImageProblem("图片数据为空")
    if body_size > 4 * ((_MAX_IMAGE_BYTES + 2) // 3):
        raise _ImageProblem("图片文件超过 24 MiB")
    body = url[comma + 1:]
    try:
        data = base64.b64decode(body, validate=True)
    except (binascii.Error, ValueError):
        raise _ImageProblem("图片的 base64 数据损坏") from None
    if len(data) > _MAX_IMAGE_BYTES:
        raise _ImageProblem("图片文件超过 24 MiB")

    try:
        with Image.open(io.BytesIO(data), formats=_RASTER_FORMATS) as opened:
            width, height = opened.size
            if width < 1 or height < 1 or width * height > _MAX_IMAGE_PIXELS:
                raise _ImageProblem("图片超过 2400 万像素或尺寸无效")
            wire_mime = _WIRE_MIME.get(opened.format or "")
            if wire_mime:
                # A recognizable header alone is not a readable image. Verify
                # checksums (PNG) and read pixels (JPEG/WebP truncated data).
                opened.verify()
                with Image.open(io.BytesIO(data), formats=(opened.format,)) as verified:
                    verified.load()
                head = f"data:{wire_mime};base64,"
                if url.startswith(head) and comma == len(head) - 1:
                    return url, 0
                if len(head) + body_size > output_limit:
                    raise _ImageProblem("本次请求需转换的图片过多")
                return head + body, len(head) + body_size
            if getattr(opened, "is_animated", False):
                raise _ImageProblem("不支持将这种多帧图片转为静态图")

            # Preserve full dimensions, orientation and alpha of single-frame
            # inputs. Never flatten an unsupported animation to its first frame.
            ImageOps.exif_transpose(opened, in_place=True)
            if opened.mode in _PNG_MODES:
                frame = opened
            else:
                keep_alpha = "A" in opened.getbands() or "transparency" in opened.info
                frame = opened.convert("RGBA" if keep_alpha else "RGB")
            head = "data:image/png;base64,"
            cap = min(_MAX_IMAGE_BYTES, max(0, (output_limit - len(head)) // 4 * 3))
            with _CappedBuffer(cap) as output:
                frame.save(output, format="PNG")
                with output.getbuffer() as buffer:
                    result = head + base64.b64encode(buffer).decode("ascii")
            return result, len(result)
    except _ImageProblem:
        raise
    except Image.DecompressionBombError:
        raise _ImageProblem("图片超过 2400 万像素") from None
    except (OSError, ValueError, SyntaxError, EOFError, OverflowError, TypeError, IndexError, struct.error):
        raise _ImageProblem("图片损坏或本机无法识别其格式") from None


def _normalize_part(part: dict[str, Any], image_budget: int) -> tuple[dict[str, Any], int]:
    holder = part.get("image_url")
    url = holder.get("url") if isinstance(holder, dict) else holder
    if not isinstance(url, str):
        raise _ImageProblem("缺少可读的图片地址")
    if url[:5].casefold() == "data:":
        normalized, added = _normalize_inline(url, image_budget)
    elif url.startswith(("https://", "http://")):
        normalized, added = url, 0
    else:
        raise _ImageProblem("图片地址不是已附带数据或网页图片链接")
    if part.get("type") == "image_url" and isinstance(holder, dict):
        if normalized == url:
            return part, added
        return {**part, "image_url": {**holder, "url": normalized}}, added

    # A stored Responses-style image part may be replayed into Chat. Keep its
    # detail option, but use the Chat shape for the selected route.
    region = dict(holder) if isinstance(holder, dict) else {}
    if "detail" in part:
        region.setdefault("detail", part["detail"])
    region["url"] = normalized
    return {"type": "image_url", "image_url": region}, added


def normalize_opencode_go_images(messages: Sequence[dict[str, Any]]) -> None:
    """Normalize every Chat image, including history, without editing source messages."""
    # A prior completed assistant reply is evidence of history, unlike the
    # array tail (which may only be generated system notices) or run-relative step.
    completed_reply = next(
        (
            index for index in range(len(messages) - 1, -1, -1)
            if messages[index].get("role") == "assistant"
            and not messages[index].get("tool_calls")
            and isinstance(messages[index].get("content"), str)
            and bool(messages[index]["content"].strip())
        ),
        -1,
    )
    remaining = _MAX_REWRITTEN_CHARS
    for index, message in enumerate(messages):
        content = message.get("content")
        if not isinstance(content, list):
            continue
        updated = None
        image_index = 0
        for offset, part in enumerate(content):
            if not isinstance(part, dict) or part.get("type") not in {"image_url", "input_image"}:
                continue
            try:
                normalized, added = _normalize_part(part, remaining)
            except _ImageProblem as error:
                reference = f"messages[{index}].image[{image_index}]"
                if index >= completed_reply:
                    raise ValueError(
                        f"OpenCode Go 无法读取本轮或未确认是历史的图片（{reference}）：{error}。"
                        "请用有效的 PNG、JPEG 或 WebP 重新发送；如果超出限额，请先缩小图片。"
                    ) from None
                normalized = {
                    "type": "text",
                    "text": (
                        f"[历史图片不可读（{reference}）：{error}。原图未更改。"
                        "不要根据该图片猜测；若回答依赖它，请告知用户并请其重新发送原图。]"
                    ),
                }
                added = 0
            if normalized is not part:
                if updated is None:
                    updated = list(content)
                updated[offset] = normalized
            remaining -= added
            image_index += 1
        if updated is not None:
            message["content"] = updated
