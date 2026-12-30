"""Shared attachment bytes for file reads and automatically delivered screen captures."""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib

IMAGE_DATA_URL_METADATA_KEY = "image_data_url"

# The bytes the UI renders and the snapshot stores are a preview, not the
# original: a session that reads a handful of scene sheets otherwise grows by
# hundreds of MB of full-size PNG.  The original stays on disk (re-reading the
# file is how the model inspects detail again) and the model's *first* view is
# served from the untouched bytes carried on the tool result, so capping this
# copy changes nothing the model can see.
PREVIEW_IMAGE_MAX_SIDE = 1600
PREVIEW_IMAGE_QUALITY = 85


def _image_preview_data_url(raw_bytes: bytes, original: str) -> str:
    """Downscaled preview data URL for the UI + persisted artifact copy.

    The long side is capped at ``PREVIEW_IMAGE_MAX_SIDE`` and the picture is
    re-encoded (JPEG, or WebP when it carries an alpha channel).  Transparent
    images keep their alpha: flattening them onto a matte colour would change
    what the user sees over the app's theme-dependent backgrounds, and a
    lossless PNG re-encode stays far too large to be worth it — WebP keeps the
    alpha at JPEG-like size and renders in the Chromium-based WebView2/Android
    WebView targets.

    Fail open by design: an image that cannot be decoded, is animated, or would
    not get smaller keeps its original bytes untouched.
    """
    try:
        import io

        from PIL import Image
    except Exception:  # noqa: BLE001 — a missing Pillow must never break a read
        return original
    try:
        with Image.open(io.BytesIO(raw_bytes)) as opened:
            if getattr(opened, "is_animated", False):
                return original
            has_alpha = opened.mode in {"RGBA", "LA", "PA"} or (
                opened.mode == "P" and "transparency" in opened.info
            )
            source = opened.convert("RGBA" if has_alpha else "RGB")
            width, height = source.size
            longest = max(width, height)
            if longest > PREVIEW_IMAGE_MAX_SIDE:
                scale = PREVIEW_IMAGE_MAX_SIDE / longest
                source = source.resize(
                    (max(1, int(width * scale)), max(1, int(height * scale))),
                    Image.LANCZOS,
                )
            buffer = io.BytesIO()
            if has_alpha:
                source.save(buffer, format="WEBP", quality=PREVIEW_IMAGE_QUALITY, method=4)
                preview_mime = "image/webp"
            else:
                source.save(buffer, format="JPEG", quality=PREVIEW_IMAGE_QUALITY, optimize=True)
                preview_mime = "image/jpeg"
    except Exception:  # noqa: BLE001 — an undecodable picture keeps its original
        return original
    payload = buffer.getvalue()
    if not payload or len(payload) >= len(raw_bytes):
        return original
    return f"data:{preview_mime};base64,{base64.b64encode(payload).decode('ascii')}"


def compute_sha256(data: bytes) -> str:
    """Return the canonical workspace file identity."""
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


@dataclass(frozen=True, slots=True)
class ImageDelivery:
    model_data_url: str
    preview_data_url: str
    file_hash: str

    def artifact_metadata(self, path: str) -> dict[str, str]:
        """Keep only the preview and a re-readable identity in the artifact."""
        return {
            "path": path,
            "file_hash": self.file_hash,
            IMAGE_DATA_URL_METADATA_KEY: self.preview_data_url,
        }


def prepare_image_delivery(
    raw_bytes: bytes, mime: str, *, file_hash: str | None = None
) -> ImageDelivery:
    """Prepare a transient original plus the persisted/UI preview.

    This does not decide whether a model receives pixels. The common Agent
    formatter and provider adapter retain the capability and downgrade rules.
    """
    original = f"data:{mime};base64,{base64.b64encode(raw_bytes).decode('ascii')}"
    return ImageDelivery(
        model_data_url=original,
        preview_data_url=_image_preview_data_url(raw_bytes, original),
        file_hash=file_hash if file_hash is not None else compute_sha256(raw_bytes),
    )
