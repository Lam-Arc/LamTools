from __future__ import annotations

import base64
import io
import random

from PIL import Image, ImageDraw

from lamtools_core.local_models.vision_focus import focus_frame


def picture(box=None, extra=None):
    root = Image.new("RGB", (896, 504), "#10171d")
    if box:
        l, t, r, b = box
        rng = random.Random(42)
        content = Image.new("RGB", (r-l, b-t))
        content.putdata([(rng.randrange(40, 235), rng.randrange(60, 230), rng.randrange(54, 235))
                         for _ in range(content.width * content.height)])
        root.paste(content, (l, t))
    if extra:
        ImageDraw.Draw(root).rectangle(extra, fill="white")
    dst = io.BytesIO()
    root.save(dst, "JPEG", quality=85)
    return base64.b64encode(dst.getvalue()).decode("ascii")


def test_single_centered_viewport_is_focused():
    j = picture((210, 130, 686, 374))
    f = focus_frame(j)
    assert f is not None and .26 < f.coverage < .40
    with Image.open(io.BytesIO(base64.b64decode(f.jpeg))) as i:
        assert 470 <= i.width < 530 and 240 <= i.height < 300


def test_neutral_background_not_mistaken_for_viewport():
    assert focus_frame(picture()) is None


def test_do_not_focus_when_material_content_exists_outside_main_rectangle():
    assert focus_frame(picture((200, 125, 696, 379), (40, 112, 135, 390))) is None


def test_asymmetric_dock_view_is_not_zoomed():
    assert focus_frame(picture((45, 95, 540, 410))) is None


def test_fullscreen_preserved():
    assert focus_frame(picture((0, 0, 896, 504))) is None

def test_installed_tide_can_restore_explicit_local_vision_settings(tmp_path, monkeypatch):
    import json
    from lamtools_core.local_models import tide_compact as tide

    monkeypatch.setattr(tide, "vision_from_env", lambda env: dict(env))
    assert tide.configured_vision(tmp_path, {}) is None
    config = tmp_path / "tide-vision.json"
    config.write_text(json.dumps({"exe": "local tool", "mmproj": "local model"}), encoding="utf-8")
    assert tide.configured_vision(tmp_path, {}) == {
        "SUNDAY_TIDE_VISION_EXE": "local tool",
        "SUNDAY_TIDE_VISION_MMPROJ": "local model",
    }
    explicit = {"SUNDAY_TIDE_VISION_EXE": "explicit override"}
    assert tide.configured_vision(tmp_path, explicit) == explicit
