import base64
from pathlib import Path
import runpy
import xml.etree.ElementTree as ET


def test_boot_bitmap_uses_sunday_png_when_launcher_can_be_adaptive(tmp_path):
    script = Path(__file__).resolve().parents[1] / "android-host/scripts/android_project.py"
    sync = runpy.run_path(str(script))["sync_android_theme"]
    res = tmp_path / "app/src/main/res"
    icon = res / "mipmap-mdpi/ic_launcher.png"
    icon.parent.mkdir(parents=True)
    icon.write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLbtAAAAABJRU5ErkJggg=="
    ))
    adaptive = res / "mipmap-anydpi-v26/ic_launcher.xml"
    adaptive.parent.mkdir()
    adaptive.write_text("<adaptive-icon/>", encoding="utf-8")
    splash = res / "drawable/sunday_boot_background.xml"
    sync.__globals__.update(BOOT_DRAWABLE=splash, BOOT_COLORS=res / "values/sunday_boot_colors.xml", BOOT_THEMES=())

    assert sync() == 0
    # user:“闪退”+(启动背景必须引用独立的 Sunday 位图，避开自适应应用图标)。
    bitmap = ET.parse(splash).find(".//bitmap")
    assert bitmap is not None
    assert bitmap.attrib["{http://schemas.android.com/apk/res/android}src"] == "@drawable/sunday_boot_mark"
    assert (res / "drawable-mdpi/sunday_boot_mark.png").read_bytes() == icon.read_bytes()
    assert sync() == 0
