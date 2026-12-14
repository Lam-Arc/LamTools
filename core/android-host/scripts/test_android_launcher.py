"""Regression test: the generated project must not inherit Tauri's or an AAR's launcher."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch
from xml.etree import ElementTree as ET

import android_project as project


class SundayLauncherTest(TestCase):
    def test_rebuild_restores_all_device_densities_and_keeps_the_brand_after_sync(self):
        canonical = project.APP_DIR.parent / "mobile/src-tauri/icons/android"
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            res = folder / "res"
            manifest = folder / "AndroidManifest.xml"
            manifest.write_text(
                '<manifest xmlns:android="http://schemas.android.com/apk/res/android">\n'
                '    <application android:icon="@mipmap/ic_launcher">\n'
                '    </application>\n</manifest>\n', encoding="utf-8"
            )
            # Simulate a clean Tauri template; without a local adaptive override a library wins.
            template = res / "mipmap-mdpi/ic_launcher.png"
            template.parent.mkdir(parents=True)
            template.write_bytes(b"template icon")
            with patch.multiple(
                project, MANIFEST=manifest, BOOT_THEMES=(),
                BOOT_DRAWABLE=res / "drawable/sunday_boot_background.xml",
                BOOT_COLORS=res / "values/sunday_boot_colors.xml",
            ):
                self.assertEqual(project.sync_android_theme(), project.EXIT_OK)
                self.assertEqual(project.sync_manifest(), project.EXIT_OK)
                for source in canonical.glob("*/*"):
                    if source.is_file():
                        self.assertEqual((res / source.relative_to(canonical)).read_bytes(), source.read_bytes())
                for density in ("mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi"):
                    self.assertEqual(
                        (res / f"drawable-{density}/sunday_boot_mark.png").read_bytes(),
                        (canonical / f"mipmap-{density}/ic_launcher.png").read_bytes(),
                    )
                for name in ("ic_launcher", "ic_launcher_round"):
                    self.assertEqual(
                        (res / f"mipmap-anydpi-v26/{name}.xml").read_bytes(),
                        (canonical / "mipmap-anydpi-v26/ic_launcher.xml").read_bytes(),
                    )
                app = ET.parse(manifest).find("application")
                for attr, resource in (("icon", "ic_launcher"), ("roundIcon", "ic_launcher_round")):
                    self.assertEqual(app.attrib[f"{{http://schemas.android.com/apk/res/android}}{attr}"], f"@mipmap/{resource}")
                before = {p: p.stat().st_mtime_ns for p in folder.rglob("*") if p.is_file()}
                self.assertEqual(project.sync_android_theme(), project.EXIT_OK)
                self.assertEqual(project.sync_manifest(), project.EXIT_OK)
                self.assertEqual(before, {p: p.stat().st_mtime_ns for p in folder.rglob("*") if p.is_file()})
                with patch.object(project, "LAUNCHER_SOURCE", folder / "missing"):
                    self.assertEqual(project.sync_android_theme(), project.EXIT_PROJECT)


if __name__ == "__main__":
    main()
